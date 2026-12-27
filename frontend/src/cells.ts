import type { Cell, Index } from './api'

/** What a cell shows: the text of the code, and next to it what this means, if that says more. */
export function shown(cell: Cell): { text: string; more: string } {
  const value = cell.v
  if (cell.t === 'int' && typeof value === 'number') {
    const text = cell.r.replace(/[uUlL]+$/, '')
    return { text, more: String(value) === text ? '' : String(value) }
  }
  if (cell.t === 'text') return { text: typeof value === 'string' ? value : cell.r, more: '' }
  if (cell.t === 'expression' && typeof value === 'number') return { text: String(value), more: cell.r }
  const known = typeof value === 'number' || typeof value === 'string'
  const text = cell.r.replace(/^\([\w ]+\)\s*(?=[A-Za-z_&])/, '') // without a cast
  return { text, more: known && String(value) !== text ? String(value) : '' }
}

/** For numbers that people know as hexadecimal, such as a CAN ID or a DTC. */
export const hex = (value: unknown) => (typeof value === 'number' && Number.isSafeInteger(value) && value > 9 ? `0x${value.toString(16).toUpperCase()}` : '')

export function titleOf(data: Index, id: string): string {
  const table = data.tables.find((t) => t.id === id)
  return table?.module === 'Overview' ? table.title : (table?.symbol ?? id)
}
