import { nameParts } from './format'
import type { Drawing } from './graph'

const LONGEST = 8000 // a browser makes no picture that is much larger

export interface Text { above?: string; name: string; below?: string; look?: 'focus' | 'rest' }

/** Lines that are not wider than the room. A copy of what the page does with the name. */
export function wrapped(name: string, room: number, widthOf: (text: string) => number): string[] {
  const lines = ['']
  for (const part of nameParts(name)) {
    const last = lines.at(-1)!
    if (last && widthOf(last + part) > room) lines.push(part)
    else lines[lines.length - 1] = last + part
  }
  return lines
}

/** The whole drawing as a PNG, for a report or a mail, in the colors of the page. */
export async function savePicture(drawing: Drawing, textOf: (key: string) => Text, name: string): Promise<void> {
  const style = getComputedStyle(document.documentElement)
  const color = (key: string) => style.getPropertyValue(`--${key}`).trim()
  const scale = Math.min(2, LONGEST / drawing.width, LONGEST / drawing.height)
  const canvas = document.createElement('canvas')
  canvas.width = Math.ceil(drawing.width * scale)
  canvas.height = Math.ceil(drawing.height * scale)
  const pen = canvas.getContext('2d')
  if (!pen) throw new Error('The browser cannot make the picture.')
  const font = (size: number) => { pen.font = `${size}px ${color('font')}` }
  pen.scale(scale, scale)
  pen.fillStyle = color('plot')
  pen.fillRect(0, 0, drawing.width, drawing.height)
  for (const line of drawing.lines) {
    pen.strokeStyle = pen.fillStyle = color(line.way ? 'text' : 'edge')
    pen.lineWidth = line.way ? 2.5 : line.thick ?? 1
    pen.stroke(new Path2D(line.path))
    // The last point of the path, and the arrow comes from the left or from the right
    const [x, y] = line.path.split(' ').slice(-2).map(Number) as [number, number]
    const side = drawing.places.get(line.to)!.x < x - 1 ? 1 : -1
    pen.fill(new Path2D(`M${x} ${y}l${side * 9} -4.5v9z`))
  }
  pen.textBaseline = 'middle'
  for (const [key, { x, y, width, height }] of drawing.places) {
    const { above, name: text, below, look } = textOf(key)
    pen.beginPath()
    pen.roundRect(x, y, width, height, 6)
    pen.fillStyle = color(look === 'focus' ? 'on-soft' : 'chrome')
    pen.strokeStyle = color(look === 'focus' ? 'on-text' : 'edge')
    pen.lineWidth = 1
    pen.setLineDash(look === 'rest' ? [4, 3] : [])
    pen.fill()
    pen.stroke()
    font(14)
    const names = wrapped(text, width - 20, (part) => pen.measureText(part).width).map((line) => [line, 14, 'text'] as const)
    const lines = [...(above ? [[above, 12, 'text-2'] as const] : []), ...names, ...(below ? [[below, 12, 'text-2'] as const] : [])]
    lines.forEach(([line, size, ink], i) => {
      font(size)
      pen.fillStyle = color(ink)
      pen.fillText(line, x + 10, y + height / 2 + (i - (lines.length - 1) / 2) * 18, width - 14)
    })
  }
  pen.setLineDash([])
  font(12)
  pen.textAlign = 'center'
  const said: { x: number; y: number; room: number }[] = []
  for (const { label, middle } of drawing.lines) {
    const room = pen.measureText(label).width + 8
    // Where many lines meet, one label would hide another one
    if (!label || said.some((s) => Math.abs(s.y - middle.y) < 17 && Math.abs(s.x - middle.x) < (s.room + room) / 2)) continue
    said.push({ ...middle, room })
    pen.fillStyle = color('plot')
    pen.fillRect(middle.x - room / 2, middle.y - 8, room, 16)
    pen.fillStyle = color('text-2')
    pen.fillText(label, middle.x, middle.y)
  }
  const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done))
  if (!blob) throw new Error('The browser cannot make the picture.')
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = `${name.replace(/[^\w.-]+/g, '_')}.png`
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 10_000)
}
