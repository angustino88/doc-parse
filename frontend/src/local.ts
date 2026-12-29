/** Folders on this PC that the browser may read again, so that a project can be refreshed from them. */

import { type ArxmlFile, placesIn } from './arxml'
import { isUseful, type Picked, SKIPPED } from './files'
import { checksum } from './sync'

type Mode = 'read' | 'readwrite'

// Only Chrome and Edge have these, and only on localhost or with HTTPS
declare global {
  interface Window { showDirectoryPicker?: (options?: { id?: string; mode?: Mode }) => Promise<FileSystemDirectoryHandle> }
  interface DataTransferItem { getAsFileSystemHandle?: () => Promise<FileSystemHandle | null> }
  interface FileSystemDirectoryHandle {
    queryPermission?: (options: { mode: Mode }) => Promise<PermissionState>
    requestPermission?: (options: { mode: Mode }) => Promise<PermissionState>
  }
}

export const canKeep = () => !!window.showDirectoryPicker

/** Null: somebody closed the window without a choice. */
export async function pickFolder(mode: Mode = 'read'): Promise<FileSystemDirectoryHandle | null> {
  try {
    return await window.showDirectoryPicker!({ id: 'code', mode })
  } catch (problem) {
    if ((problem as Error).name === 'AbortError') return null
    throw problem
  }
}

/** The useful files, with the same paths as when the folder is dropped or chosen in the old way. */
export async function filesOf(folder: FileSystemDirectoryHandle): Promise<Picked[]> {
  const found: Picked[] = []
  const walk = async (from: FileSystemDirectoryHandle, place: string): Promise<void> => {
    const files: Promise<Picked>[] = []
    for await (const entry of from.values()) {
      const path = `${place}/${entry.name}`
      if (entry.kind === 'directory') {
        if (!SKIPPED.has(entry.name.toLowerCase())) await walk(entry as FileSystemDirectoryHandle, path)
      } else if (isUseful(path)) files.push((entry as FileSystemFileHandle).getFile().then((file) => ({ path, file })))
    }
    found.push(...(await Promise.all(files)))
  }
  await walk(folder, folder.name)
  return found
}

async function findFile(folder: FileSystemDirectoryHandle, path: string): Promise<FileSystemFileHandle | null> {
  for (const place of placesIn(folder.name, path)) {
    try {
      let at = folder
      for (const part of place.slice(0, -1)) at = await at.getDirectoryHandle(part)
      return await at.getFileHandle(place.at(-1)!)
    } catch (problem) {
      if (!['NotFoundError', 'TypeMismatchError'].includes((problem as Error).name)) throw problem
    }
  }
  return null
}

/**
 * Writes changed files into the folder on this PC. First it looks at all of them: if one is not as the server knows it,
 * somebody changed it there, and nothing at all is written.
 */
export async function writeFiles(folder: FileSystemDirectoryHandle, files: ArxmlFile[], load: (file: ArxmlFile) => Promise<Blob>): Promise<void> {
  const found: { file: ArxmlFile; handle: FileSystemFileHandle }[] = []
  for (const file of files) {
    const handle = await findFile(folder, file.path)
    if (!handle) throw new Error(`“${file.path}” is not in the folder “${folder.name}”. Choose the folder that this project is from.`)
    const now = await checksum(await handle.getFile())
    if (now !== file.sum && !file.expected.includes(now ?? '')) throw new Error(`“${file.path}” was changed on this PC meanwhile, so nothing was written. Refresh first, and then choose which one counts.`)
    if (now !== file.sum) found.push({ file, handle })
  }
  const data = await Promise.all(found.map(({ file }) => load(file)))
  for (const [i, { handle }] of found.entries()) {
    const out = await handle.createWritable()
    await out.write(data[i]!)
    await out.close()
  }
}

// The browser can store the way to a folder, but only in a database

function store<T>(mode: IDBTransactionMode, work: (all: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return new Promise((done, fail) => {
    const opening = indexedDB.open('doc-parse', 1)
    opening.onupgradeneeded = () => opening.result.createObjectStore('folders')
    opening.onerror = () => fail(opening.error)
    opening.onsuccess = () => {
      const request = work(opening.result.transaction('folders', mode).objectStore('folders'))
      request.onsuccess = () => { done(request.result); opening.result.close() }
      request.onerror = () => { fail(request.error); opening.result.close() }
    }
  })
}

// Without the database, such as in a private window, the folder has to be chosen again. That is no error
export const remember = (project: string, folder: FileSystemDirectoryHandle) => store('readwrite', (all) => all.put(folder, project)).then(() => {}, () => {})
export const forget = (project: string) => store('readwrite', (all) => all.delete(project)).then(() => {}, () => {})
export const recall = (project: string) => store<FileSystemDirectoryHandle | undefined>('readonly', (all) => all.get(project)).catch(() => undefined)
