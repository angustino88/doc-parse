/** What is chosen or dropped in the page, and which of it is sent. */

export interface Picked {
  path: string
  file: File
}

export const ARCHIVES = ['.zip', '.tar', '.tar.gz', '.tgz', '.tar.xz', '.tar.bz2']
const EXTENSIONS = ['.c', '.h', '.csv', '.txt', '.arxml']
export const SKIPPED = new Set(['.git', '.svn', '.github', 'node_modules', '__pycache__', '__macosx'])

export const isArchive = (path: string) => ARCHIVES.some((end) => path.toLowerCase().endsWith(end))

/** The same rule is in backend/app/parsing/scan.py, which checks it again. */
export function isUseful(path: string): boolean {
  const parts = path.toLowerCase().split('/')
  const name = parts.pop() ?? ''
  const dot = name.lastIndexOf('.')
  return dot > 0 && EXTENSIONS.includes(name.slice(dot)) && !parts.some((part) => SKIPPED.has(part))
}

export function fromInput(files: Iterable<File>): Picked[] {
  return [...files].map((file) => ({ path: file.webkitRelativePath || file.name, file }))
}

/** Folders can be dropped too, but the browser only gives them away piece by piece. */
export async function fromDrop(items: DataTransferItemList): Promise<Picked[]> {
  // All of it at once: after the first wait, the list is empty
  const entries = [...items].map((item) => item.webkitGetAsEntry()).filter((entry) => entry !== null)
  const found: Picked[] = []
  const walk = async (entry: FileSystemEntry): Promise<void> => {
    const path = entry.fullPath.replace(/^\//, '')
    if (entry.isFile) {
      if (!isUseful(path) && !isArchive(path)) return
      const file = await new Promise<File>((done, fail) => (entry as FileSystemFileEntry).file(done, fail))
      found.push({ path, file })
    } else if (!SKIPPED.has(entry.name.toLowerCase())) {
      const reader = (entry as FileSystemDirectoryEntry).createReader()
      for (;;) {
        const part = await new Promise<FileSystemEntry[]>((done, fail) => reader.readEntries(done, fail))
        if (!part.length) break // a browser gives at most 100 at a time
        for (const inner of part) await walk(inner)
      }
    }
  }
  for (const entry of entries) await walk(entry)
  return found
}

/** Useful files of a folder. An archive only counts when it was chosen itself, and not when a folder has it somewhere. */
export function choose(picked: Picked[]): Picked[] {
  return picked.filter(({ path }) => isUseful(path) || (isArchive(path) && !path.includes('/')))
}

const MOST_FILES = 300
const MOST_BYTES = 24_000_000

/** Many small files together, so that not each of them needs a request. */
export function batches(files: Picked[]): Picked[][] {
  const result: Picked[][] = []
  let current: Picked[] = []
  let size = 0
  for (const entry of files) {
    if (current.length && (current.length >= MOST_FILES || size + entry.file.size > MOST_BYTES)) {
      result.push(current)
      current = []
      size = 0
    }
    current.push(entry)
    size += entry.file.size
  }
  if (current.length) result.push(current)
  return result
}

export function nameOf(files: Picked[]): string {
  const first = files[0]?.path ?? ''
  const top = first.split('/')[0] ?? ''
  if (first.includes('/') && files.every(({ path }) => path.startsWith(`${top}/`))) return top
  if (files.length === 1) {
    const end = ARCHIVES.filter((a) => first.toLowerCase().endsWith(a)).sort((a, b) => b.length - a.length)[0]
    return first.slice(0, first.length - (end?.length ?? 0))
  }
  return 'Files'
}
