/** The widths that somebody gave the columns of a table, by the key of the column. */
export type Widths = Record<string, number>

const NARROWEST = 40
const WIDEST = 3000
export const limited = (width: number) => Math.round(Math.min(WIDEST, Math.max(NARROWEST, width)))

/** What is stored can be from another version, or broken. */
export function readWidths(stored: string | null): Widths {
  try {
    const found: unknown = JSON.parse(stored ?? '{}')
    if (typeof found !== 'object' || found === null || Array.isArray(found)) return {}
    return Object.fromEntries(Object.entries(found).filter(([, width]) => Number.isFinite(width)).map(([key, width]) => [key, limited(width as number)]))
  } catch { return {} }
}

let pen: CanvasRenderingContext2D | null | undefined
/** If a text is cut off in this room. Not measured if the length alone says it, because each cell asks this. */
export function tooLong(text: string, room: number): boolean {
  if (text.length * 14 <= room) return false
  if (text.length * 3 > room) return true
  pen ??= document.createElement('canvas').getContext('2d')
  if (!pen) return true
  pen.font = `14px ${getComputedStyle(document.body).fontFamily}`
  return pen.measureText(text.replace(/\d/g, '0')).width + 1 > room // all digits are as wide as a 0 on the page
}
