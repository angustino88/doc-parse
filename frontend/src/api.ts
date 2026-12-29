export interface Summary {
  files: number; modules: number; tables: number; rows: number; problems: number
  checks: Record<CheckState, number>
}
export interface Variant {
  id: string; name: string; folder: string; overlay: string | null; files: number
  status: 'waiting' | 'working' | 'ready' | 'failed'; error: string; summary?: Summary
}
export interface Project {
  id: string; name: string; created: string; refreshed?: string
  /** Which version it is, and how many files are different from the one before. `of`: this is an earlier version of that project */
  number?: number; changed?: number; of?: string; kept?: boolean
  source: { kind: 'upload' | 'github' | 'example'; label?: string; address?: string; ref?: string; commit?: string; folder?: string }
  status: 'uploading' | 'working' | 'ready' | 'failed'; step: string; progress: number; error: string
  files: number; variants: Variant[]
  /** Null: only the project itself is shared, with everyone. `role` is what this person can do */
  workspace: string | null; role: Role; shared: boolean; added_by: string
}
export type Role = 'view' | 'edit' | 'owner'
/** `local`: there is no login, and one person has everything. */
export interface User { id: string; name: string; username: string; admin: boolean; local: boolean }
export interface LoginConfig { authority: string; client_id: string }
/** `first`: the one that its owner always has. The key of the link is only there for the owner. */
export interface Workspace {
  id: string; name: string; role: Role; owner: string; mine: boolean; first: boolean
  projects: number; members: number; is_new: boolean; link_key: string | null; link_edit: boolean
}
export interface Member { user_id: string; name: string; username: string; can_edit: boolean }
export interface Person { name: string; username: string }
export interface AccessRequest extends Person { workspace_id: string; workspace: string; user_id: string; project: string | null }
export interface Module {
  name: string; group: string; about: string; files: string[]; version: string; generator: string; editors: string[]; configured: boolean
}
export interface Column { name: string; source: 'struct' | 'comment' | 'header' | 'bits' | 'position'; note: string; group: number | null }
/** Columns of an object from the same place: file, array or define, why it belongs to the object */
export interface Group { title: string; symbol: string; how: string; own: boolean }
export interface Table {
  id: string; module: string; symbol: string; kind: string; type: string; file: string; line: number
  title: string; rows: number; problems: string[]; columns: Column[]; groups: Group[]; arrays: number; named: boolean; second: boolean
}
export type CheckState = 'ok' | 'failed' | 'skipped'
export interface Check { id: string; title: string; state: CheckState; detail: string; examples: string[] }
export interface Index { variant: Variant; summary: Summary; modules: Module[]; tables: Table[]; checks: Check[] }
/** raw text, value, kind, symbols, link to [table, row], or for a list several: [name, table, row] */
export interface Cell { r: string; v?: number | string | boolean | null | unknown[]; t: string; s?: string[]; to?: [string, number]; links?: [string, string | null, number][] }
/** Where a group of columns is from: table, row, file, line */
export type Origin = [string | null, number | null, string, number]
/** position, index in the array, name, line, cells, second name, kind, array, and of an object the origins */
export interface Row { p: number; i: number; n: string; l: number; c: (Cell | null)[]; m?: string; k?: string; a?: string; o?: (Origin | null)[] }
export interface Thing { table: string; row: number; name: string }
export interface Use extends Thing { index: number; column: string; file: string; line: number; objects: Thing[] }
export interface Related { objects: Thing[]; used: Use[]; used_total: number }
/** For the graph. `label` is what it is to the other one, and `away` if the arrow goes to it. `others`: how many more it has itself */
export interface Neighbour extends Thing { index: number; label: string; away: boolean; others: number }
export interface Neighbours { node: Thing & { index: number }; links: Neighbour[]; total: number }
/** The steps from one object to another one. Each says what it is to the one before */
export interface Way { to: Thing & { index: number }; steps: Neighbour[]; stopped: boolean }
interface Uses { from: string; to: string; count: number }
/** `tables` are the tables between which these links are */
export interface ModuleLink extends Uses { tables: Uses[] }
export interface Places { name?: string; total: number; files: { file: string; total?: number; lines: { line: number; text: string }[] }[] }
export interface Macro { module: string; name: string; raw: string; value?: number | string | boolean; kind: string; file: string; line: number; comment?: string }
export interface Note { level: 'error' | 'warning' | 'info'; about: string; text: string; count: number; places: string[] }
export interface Found {
  tables: string[]; rows: { table: string; row: number; name: string; why?: string }[]; rows_total: number; macros: Macro[]; macros_total: number
}
export type Change = 'changed' | 'renamed' | 'new' | 'gone'
/** How many objects of one kind differ. Missing: places that only one side has, so they are not compared */
export type Kind = { id: string; title: string; same: number; missing: { symbol: string; only: 'a' | 'b' }[] } & Record<Change, number>
/** One object that differs, with its row on both sides. The print is another one as soon as anything of it changes. If it was renamed: its new name, and why it is the same one */
export interface Changed { state: Change; name: string; subject: string; print: string; to?: string; why?: string; a: number | null; b: number | null; changes: { symbol: string; name: string; a: string | null; b: string | null }[] }
export interface Difference {
  objects: Kind[]
  tables: { id: string; a: number | null; b: number | null }[]
  macros: { module: string; name: string; a: string | null; b: string | null; print: string }[]
  macros_total: number
}
export interface FileEntry { path: string; module: string; bytes: number }
/** Some lines of a file, and by line number the objects that begin there */
export interface Window { file: string; first: number; total: number; lines: string[]; about: Record<number, Thing[]> }
export interface Size { added: number; removed: number }
/** A report can be older than the code. Size of the change: of everything, and of the code without comments and spaces */
export interface ChangedFile { id: string; name: string; a: string | null; b: string | null; state: Change; print: string; report: boolean; all: Size; code: Size }
export interface ChangedFiles { files: ChangedFile[]; same: number }
/** sign, line before, line after, text */
export type DiffLine = [' ' | '+' | '-', number | null, number | null, string]
export interface FileDiff { a: string | null; b: string | null; total: number; next: number | null; hunks: DiffLine[][]; about_a: Record<number, Thing[]>; about_b: Record<number, Thing[]> }
/** The code of two objects from one array or define. The id is of the whole file, if both have it. */
export interface ObjectCode { symbol: string; same: boolean; a: { file: string; line: number } | null; b: { file: string; line: number } | null; id: string | null; lines: DiffLine[] }
export interface Page<T> { total: number; rows: T[] }

const ROOT = '/api/v1'

function reason(status: number, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map((d: { msg?: string }) => d.msg).join('. ')
  if (status === 413) return 'This is too large to upload.'
  if (status >= 502 && status <= 504) return 'The server does not answer. It may be starting.'
  return `The server answered with an error (${status}).`
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

const ME = '/auth/me'

/** Any request can find out that the session has ended. Then the page asks who this is, so that question must not say it again. */
function failed(path: string, status: number, body: unknown): ApiError {
  if (status === 401 && path !== ME) dispatchEvent(new Event('session-ended'))
  return new ApiError(reason(status, body), status)
}

/** For an answer to something that was not asked with `call`. */
export const reasonOf = (status: number, body: unknown) => failed('', status, body)

export async function call<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  let answer: Response
  try {
    answer = await fetch(ROOT + path, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new Error('The server cannot be reached.')
  }
  const data = answer.status === 204 ? null : await answer.json().catch(() => null)
  if (!answer.ok) throw failed(path, answer.status, data)
  return data as T
}

/** With progress, which fetch does not have for what is sent. */
export function send(path: string, form: FormData, progress: (bytes: number) => void, signal: AbortSignal): Promise<void> {
  return new Promise((done, fail) => {
    const request = new XMLHttpRequest()
    request.open('POST', ROOT + path)
    request.responseType = 'json'
    request.upload.onprogress = (event) => progress(event.loaded)
    request.onload = () => (request.status < 300 ? done() : fail(failed(path, request.status, request.response)))
    request.onerror = () => fail(new Error('The connection to the server was lost.'))
    request.onabort = () => fail(new DOMException('Cancelled', 'AbortError'))
    signal.addEventListener('abort', () => request.abort())
    request.send(form)
  })
}

export function search(values: Record<string, string | number | boolean | undefined>): string {
  const found = new URLSearchParams()
  for (const [key, value] of Object.entries(values)) if (value !== undefined && value !== '') found.set(key, String(value))
  return `?${found}`
}

export const titleOfThings = (data: Index, things: Thing[]) =>
  things.map((t) => `${data.tables.find((table) => table.id === t.table)?.title || t.table}: ${t.name}`).join('\n')

export const variantPath = (project: string, variant: string) => `/projects/${encodeURIComponent(project)}/variants/${encodeURIComponent(variant)}`

/** The rows of a table as an Excel file, as the page shows them. */
export const tableAddress = (path: string, values: Record<string, string | number | boolean | undefined>) => `${ROOT}${path}/table/export${search(values)}`

export const reportAddress = (project: string, query: Record<string, string | undefined>, kind: 'xlsx' | 'docx') =>
  `${ROOT}/projects/${encodeURIComponent(project)}/compare/export/${kind}${search(query)}`

export function exportAddress(project: string, variant: string, kind: string, modules: string[]): string {
  const query = new URLSearchParams(modules.map((name) => ['modules', name]))
  return `${ROOT}${variantPath(project, variant)}/export/${kind}${modules.length ? `?${query}` : ''}`
}
