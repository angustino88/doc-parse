export interface Summary {
  files: number; modules: number; tables: number; rows: number; problems: number
  checks: Record<CheckState, number>
}
export interface Variant {
  id: string; name: string; folder: string; overlay: string | null; files: number
  status: 'waiting' | 'working' | 'ready' | 'failed'; error: string; summary?: Summary
}
export interface Project {
  id: string; name: string; created: string
  source: { kind: 'upload' | 'github' | 'example'; label?: string; address?: string; ref?: string; commit?: string; folder?: string }
  status: 'uploading' | 'working' | 'ready' | 'failed'; step: string; progress: number; error: string
  files: number; variants: Variant[]
}
export interface Module {
  name: string; group: string; about: string; files: string[]; version: string; generator: string; editors: string[]; configured: boolean
}
export interface Column { name: string; source: 'struct' | 'comment' | 'header' | 'bits' | 'position'; note: string }
export interface Table {
  id: string; module: string; symbol: string; kind: string; type: string; file: string; line: number
  title: string; rows: number; problems: string[]; columns: Column[]; arrays: number; named: boolean; second: boolean
}
export type CheckState = 'ok' | 'failed' | 'skipped'
export interface Check { id: string; title: string; state: CheckState; detail: string; examples: string[] }
export interface Index { variant: Variant; summary: Summary; modules: Module[]; tables: Table[]; checks: Check[] }
/** raw text, value, kind, symbols, link to [table, row] */
export interface Cell { r: string; v?: number | string | boolean | null | unknown[]; t: string; s?: string[]; to?: [string, number] }
/** position, index in the array, name, line, cells, second name, kind, array */
export interface Row { p: number; i: number; n: string; l: number; c: (Cell | null)[]; m?: string; k?: string; a?: string }
export interface Macro { module: string; name: string; raw: string; value?: number | string | boolean; kind: string; file: string; line: number; comment?: string }
export interface Note { level: 'error' | 'warning' | 'info'; about: string; text: string; count: number; places: string[] }
export interface Found {
  tables: string[]; rows: { table: string; row: number; name: string }[]; rows_total: number; macros: Macro[]; macros_total: number
}
export interface Difference {
  tables: { id: string; a: number | null; b: number | null }[]
  macros: { module: string; name: string; a: string | null; b: string | null }[]
  macros_total: number
}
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
  if (!answer.ok) throw new Error(reason(answer.status, data))
  return data as T
}

/** With progress, which fetch does not have for what is sent. */
export function send(path: string, form: FormData, progress: (bytes: number) => void, signal: AbortSignal): Promise<void> {
  return new Promise((done, fail) => {
    const request = new XMLHttpRequest()
    request.open('POST', ROOT + path)
    request.responseType = 'json'
    request.upload.onprogress = (event) => progress(event.loaded)
    request.onload = () => (request.status < 300 ? done() : fail(new Error(reason(request.status, request.response))))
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

export const variantPath = (project: string, variant: string) => `/projects/${encodeURIComponent(project)}/variants/${encodeURIComponent(variant)}`

export function exportAddress(project: string, variant: string, kind: string, modules: string[]): string {
  const query = new URLSearchParams(modules.map((name) => ['modules', name]))
  return `${ROOT}${variantPath(project, variant)}/export/${kind}${modules.length ? `?${query}` : ''}`
}
