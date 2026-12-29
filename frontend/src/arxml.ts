/** What the page and the server say to each other about ARXML files, and small rules for it. */

import { call, reasonOf, search } from './api'

export type FileState = 'same' | 'changed' | 'new' | 'conflict'
/** `expected`: checksums that the file on the PC may have. With any other one, somebody changed it there. */
export interface ArxmlFile { path: string; state: FileState; sum: string; problem: string; configuration: boolean; expected: string[]; saved: boolean }
export interface ArxmlKind { kind: string; module: string; name: string; parent: string; count: number; values: boolean }
export interface Step { id: string; text: string; by: string; at: string }
/** A number that several containers have. `free`: the next one that nothing has, if any number will do */
export interface Twice { column: string; number: number; kind: string; free: number | null; containers: { name: string; path: string; file: string }[] }
export interface Overview { files: ArxmlFile[]; steps: Step[]; print: string; kinds: ArxmlKind[]; old: boolean; twice: Twice[] }
/** `fixed`: columns with parts of their own, which can only be read */
export interface ArxmlRow {
  file: string; print: string; number: number; name: string; path: string; kind: string; values: Record<string, string[]>
  about: string; fixed: string[]; state: '' | 'new' | 'changed'; changed: string[]; inside: number; module: boolean
}
/** `used`: something in the files has it. The others are those of AUTOSAR, and `release` is there if only one has it. */
export interface ArxmlColumn { name: string; type: string; reference: boolean; many: boolean; choices: string[]; used: boolean; release: string }
export interface Rows { total: number; all: number; columns: ArxmlColumn[]; rows: ArxmlRow[] }
export interface ArxmlContainer extends ArxmlRow {
  columns: ArxmlColumn[]; parent: string; parent_kind: string; children: { kind: string; count: number }[]; possible: string[]
  others: string[]; uses: { file: string; path: string; kind: string; column: string }[]; uses_total: number
}
export interface ArxmlChange {
  file: string; state: 'new' | 'gone' | 'changed' | 'renamed'; kind: string; name: string; path: string; to?: string; inside: number
  values: { column: string; a: string[]; b: string[] }[]
}
export interface Plan { changes: ArxmlChange[]; total: number; files: string[]; notes: string[]; print: string; done: boolean; errors?: string[] }
export interface NetworkPlan extends Plan {
  errors: string[]
  messages: { name: string; id: number; extended: boolean; way: 'rx' | 'tx'; state: 'new' | 'changed' | 'same' | 'skipped' | 'gone'; why: string }[]
  options: { nodes: { name: string; rx: number; tx: number }[]; controllers: string[]; models: { rx: string[]; tx: string[] }; order: string; messages: number }
}

/** The lists with a row for each event, NVRAM block, DID or routine. `project`: all of them in one file */
export type ListKind = 'faults' | 'blocks' | 'dids' | 'routines'
export type ListName = ListKind | 'project'
export interface ListPlan extends Plan {
  errors: string[]
  rows: { list: ListKind; name: string; state: 'new' | 'changed' | 'same' | 'gone'; why: string }[]
}

export const arxmlPath = (project: string) => `/projects/${encodeURIComponent(project)}/arxml`
export const arxmlAddress = (project: string, what: string, query: Record<string, string | boolean | undefined> = {}) => `/api/v1${arxmlPath(project)}/${what}${search(query)}`

export type Action = 'set' | 'rename' | 'copy' | 'delete' | 'new'
export const changeArxml = (project: string, action: Action, rows: ArxmlRow[], scope: string, more: Record<string, unknown> = {}) =>
  call<Plan>(arxmlPath(project), 'POST', { action, scope, targets: rows.map(({ file, print, number }) => ({ file, print, number })), ...more })

/** Sends a file, and gets an answer with it. */
export async function give<T>(project: string, what: 'sheet' | 'network' | `lists/${ListName}`, file: File, values: Record<string, string | boolean>): Promise<T> {
  const form = new FormData()
  form.append('file', file)
  for (const [name, value] of Object.entries(values)) form.append(name, String(value))
  let answer: Response
  try {
    answer = await fetch(`/api/v1${arxmlPath(project)}/${what}`, { method: 'POST', body: form })
  } catch {
    // Chrome does not send a file that was saved again after it was chosen
    throw new Error('The file could not be sent. If you saved it again meanwhile, choose it once more.')
  }
  const data: unknown = await answer.json().catch(() => null)
  if (!answer.ok) throw reasonOf(answer.status, data)
  return data as T
}

/** The code of a DTC or a DID is always read in hex, and an ID is not. */
export const shownNumber = ({ number, free }: Twice) => (free === null ? `0x${number.toString(16).toUpperCase()}` : String(number))

export const releaseNote = (release: string) => (release === '4.2' ? 'in 4.2.2, not in R22-11' : release ? 'in R22-11, not in 4.2.2' : '')

/** One value in each line. A value has no line break, or it cannot be changed in the page. */
export const linesOf = (text: string) => text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean)
export const hasBreak = (values: string[]) => values.some((value) => value.includes('\n'))
export const lastOf = (path: string) => path.slice(path.lastIndexOf('/') + 1)

/** A reference is mostly a long path. Its end says what it is. */
export const shownValue = (column: ArxmlColumn, values: string[] | undefined) => (values ?? []).map((v) => (column.reference ? lastOf(v) : v)).join(', ')

/** Folders with configuration files, so that variants with the same names can be kept apart. Not those that have all of them. */
export function foldersOf(paths: string[]): string[] {
  const count = new Map<string, number>()
  for (const path of paths) {
    const parts = path.split('/')
    for (let i = 1; i < parts.length; i++) {
      const folder = parts.slice(0, i).join('/')
      count.set(folder, (count.get(folder) ?? 0) + 1)
    }
  }
  return [...count].filter(([, n]) => n < paths.length).map(([folder]) => folder).sort()
}

/** Where a file of the project can be in a folder on this PC: the folder itself is the first part of the path, or it is not. */
export function placesIn(folder: string, path: string): string[][] {
  const parts = path.split('/')
  return parts[0] === folder && parts.length > 1 ? [parts.slice(1), parts] : [parts]
}
