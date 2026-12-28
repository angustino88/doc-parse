/** What is different between a folder and what the server has of it. */

import type { Picked } from './files'

export interface Stored { path: string; size: number; sha256: string }

/** Without HTTPS or localhost, a browser gives no checksums. Then files of the same size are sent, and the server compares them. */
export async function checksum(file: Blob): Promise<string | null> {
  if (!globalThis.crypto?.subtle) return null
  const sum = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())
  return [...new Uint8Array(sum)].map((byte) => byte.toString(16).padStart(2, '0')).join('')
}

/** An archive can have been made inside of the folder, and then has no name of the folder in its paths. */
export function align(picked: Picked[], stored: Stored[]): { files: Picked[]; known: boolean } {
  const there = new Set(stored.map((s) => s.path))
  const fits = (files: Picked[]) => files.some(({ path }) => there.has(path))
  if (fits(picked) || !stored.length) return { files: picked, known: true }
  const inside = picked.map(({ path, file }) => ({ path: path.slice(path.indexOf('/') + 1), file }))
  return fits(inside) ? { files: inside, known: true } : { files: picked, known: false }
}

export async function changes(files: Picked[], stored: Stored[]): Promise<{ send: Picked[]; gone: number }> {
  const there = new Map(stored.map((s) => [s.path, s]))
  const send: Picked[] = []
  for (const entry of files) {
    const old = there.get(entry.path)
    if (!old || old.size !== entry.file.size || old.sha256 !== (await checksum(entry.file))) send.push(entry)
    there.delete(entry.path)
  }
  return { send, gone: there.size }
}
