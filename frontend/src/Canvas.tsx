import { type FocusEvent, type KeyboardEvent, type PointerEvent, type ReactNode, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { Drawing } from './graph'
import { savePicture, type Text } from './picture'
import { message } from './ui'

const [SMALLEST, LARGEST] = [0.1, 2.5]
const EDGE = 24

interface View { x: number; y: number; zoom: number }

interface Props {
  drawing: Drawing
  /** Stays where it is when something is added around it */
  keep: string
  /** The chosen node. Its lines have a color and say what they mean. With none, all lines say it */
  lit: string
  label: string
  /** What a picture of it says in each node */
  textOf: (key: string) => Text
  /** The name of the file with the picture */
  file: string
  children: (key: string) => ReactNode
}

/** A drawing to move with the mouse or the arrow keys, and to zoom with the wheel or with + and −. */
export function Canvas({ drawing, keep, lit, label, textOf, file, children }: Props) {
  const box = useRef<HTMLDivElement>(null)
  const [view, setView] = useState<View>({ x: 0, y: 0, zoom: 1 })
  const [moving, setMoving] = useState(false)
  const [over, setOver] = useState('') // the node below the mouse
  const [room, setRoom] = useState({ width: 0, height: 0 })
  const [failed, setFailed] = useState('')
  const drag = useRef<{ x: number; y: number; view: View } | null>(null)
  const zoomAt = useCallback((by: number, x?: number, y?: number) => setView((now) => {
    const { width, height } = box.current!.getBoundingClientRect()
    const [atX, atY] = [x ?? width / 2, y ?? height / 2]
    const zoom = Math.min(LARGEST, Math.max(SMALLEST, now.zoom * by))
    return { zoom, x: atX - ((atX - now.x) * zoom) / now.zoom, y: atY - ((atY - now.y) * zoom) / now.zoom }
  }), [])
  const fit = useCallback(() => {
    const { width, height } = box.current!.getBoundingClientRect()
    const zoom = Math.max(SMALLEST, Math.min(1, (width - 2 * EDGE) / drawing.width, (height - 2 * EDGE) / drawing.height))
    setView({ zoom, x: (width - drawing.width * zoom) / 2, y: (height - drawing.height * zoom) / 2 })
  }, [drawing])

  // Everything is in sight at first. Later, the node that somebody opened stays below the mouse
  const before = useRef<Drawing | null>(null)
  useLayoutEffect(() => {
    const last = before.current
    before.current = drawing
    if (last === drawing) return
    const [from, to] = [last?.places.get(keep), drawing.places.get(keep)]
    if (!from || !to) { fit(); return }
    setView((now) => ({ ...now, x: now.x + (from.x - to.x) * now.zoom, y: now.y + (from.y - to.y) * now.zoom }))
  }, [drawing, keep, fit])

  useEffect(() => {
    const element = box.current!
    const wheel = (e: WheelEvent) => {
      e.preventDefault() // React listens to the wheel in a way that cannot do this
      const at = element.getBoundingClientRect()
      const lines = e.deltaMode === 1 ? 16 : 1
      zoomAt(Math.exp(-e.deltaY * lines * (e.ctrlKey ? 0.01 : 0.0015)), e.clientX - at.left, e.clientY - at.top)
    }
    element.addEventListener('wheel', wheel, { passive: false })
    return () => element.removeEventListener('wheel', wheel)
  }, [zoomAt])

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => { const { width, height } = entry!.contentRect; setRoom({ width, height }) })
    observer.observe(box.current!)
    return () => observer.disconnect()
  }, [])

  const press = (e: KeyboardEvent) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return
    const step = { ArrowLeft: [80, 0], ArrowRight: [-80, 0], ArrowUp: [0, 80], ArrowDown: [0, -80] }[e.key]
    if (step) setView((now) => ({ ...now, x: now.x + step[0]!, y: now.y + step[1]! }))
    else if (e.key === '+' || e.key === '=') zoomAt(1.25)
    else if (e.key === '-') zoomAt(0.8)
    else if (e.key === '0') fit()
    else return
    e.preventDefault()
  }
  const down = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button || (e.target as Element).closest('button, a')) return
    e.currentTarget.setPointerCapture(e.pointerId)
    drag.current = { x: e.clientX, y: e.clientY, view }
    setMoving(true)
  }
  const move = (e: PointerEvent) => {
    const start = drag.current
    if (start) setView({ ...start.view, x: start.view.x + e.clientX - start.x, y: start.view.y + e.clientY - start.y })
  }
  const up = () => { drag.current = null; setMoving(false) }
  // With the Tab key, the next node can be out of sight
  const focus = (e: FocusEvent) => {
    if (!(e.target as Element).matches(':focus-visible')) return
    const [node, own] = [(e.target as Element).getBoundingClientRect(), box.current!.getBoundingClientRect()]
    const off = (from: number, to: number, start: number, end: number) => (from < start + EDGE ? start + EDGE - from : to > end - EDGE ? end - EDGE - to : 0)
    const [x, y] = [off(node.left, node.right, own.left, own.right), off(node.top, node.bottom, own.top, own.bottom)]
    if (x || y) setView((now) => ({ ...now, x: now.x + x, y: now.y + y }))
  }
  // Not made again while it only moves
  const inside = useMemo(() => {
    const hovered = drawing.places.has(over)
    const at = hovered ? over : lit
    const lookOf = (line: { from: string; to: string }) => (line.from === at ? 'out' : line.to === at ? 'in' : '')
    // With the mouse on a node, only what it is connected to stays as it is
    const near = hovered ? new Set([at, ...drawing.lines.filter(lookOf).flatMap((l) => [l.from, l.to])]) : null
    const lines = drawing.lines.map((line) => ({ ...line, look: lookOf(line) })).sort((a, b) => Number(!!a.look) - Number(!!b.look))
    return (
      <>
        <svg width={1} height={1} aria-hidden>
          <defs>
            {['', 'out', 'in', 'way'].map((look) => <marker key={look} id={`arrow${look}`} className={`arrow ${look}`} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="10" markerHeight="10" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M0 0 8 4 0 8z" /></marker>)}
          </defs>
          {lines.map(({ from, to, path, look, thick, way }) => (
            <path key={`${from} ${to}`} className={`line ${look}${way ? ' way' : ''}${near && !look ? ' far' : ''}`} style={{ strokeWidth: way ? 3 : Math.max(thick ?? 1, look ? 1.75 : 1) }} d={path} markerEnd={`url(#arrow${look || (way ? 'way' : '')})`} />
          ))}
        </svg>
        {[...drawing.places].map(([key, { x, y, width, height }]) => (
          <div key={key} className={`canvas-node${near && !near.has(key) ? ' far' : ''}`} style={{ width, height, transform: `translate(${x}px, ${y}px)` }}
            onPointerEnter={(e) => { if (e.pointerType === 'mouse' && !drag.current) setOver(key) }} onPointerLeave={() => setOver('')}>{children(key)}</div>
        ))}
        {lines.filter((l) => l.label && (l.look || (!near && (l.way || !lit)))).map(({ from, to, label, middle }) => (
          <span key={`${from} ${to}`} className="line-label" style={{ transform: `translate(${middle.x}px, ${middle.y}px) translate(-50%, -50%)` }}>{label}</span>
        ))}
      </>
    )
  }, [drawing, lit, over, children])
  const hidden = view.x < -1 || view.y < -1 || view.x + drawing.width * view.zoom > room.width + 1 || view.y + drawing.height * view.zoom > room.height + 1
  const transform = `translate(${view.x}px, ${view.y}px) scale(${view.zoom})`
  return (
    <div className="canvas-box">
      <div ref={box} className={`canvas${moving ? ' moving' : ''}`} role="group" tabIndex={0} aria-label={`${label}. The arrow keys move it, + and − change its size, 0 shows all`} onKeyDown={press} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
        <div className="canvas-inside" style={{ transform }} onFocus={focus}>
          {inside}
        </div>
      </div>
      <p className="canvas-legend small"><span className="out">It points to</span><span className="in">Points to it</span></p>
      {hidden && room.width > 480 && <Map drawing={drawing} view={view} room={room} onMove={(x, y) => setView((now) => ({ ...now, x: room.width / 2 - x * now.zoom, y: room.height / 2 - y * now.zoom }))} />}
      <div className="canvas-tools">
        {failed && <span className="error-text" role="alert">{failed}</span>}
        <button onClick={() => { setFailed(''); savePicture(drawing, textOf, file).catch((error: unknown) => setFailed(message(error))) }}>Save as picture</button>
        <button aria-label="Larger" title="Larger" onClick={() => zoomAt(1.25)}>+</button>
        <button aria-label="Smaller" title="Smaller" onClick={() => zoomAt(0.8)}>−</button>
        <button onClick={fit}>Show all</button>
      </div>
    </div>
  )
}

const MAP = { width: 170, height: 110 }

/** The whole drawing, very small, with a frame around what is in sight. Only there when something is not. */
function Map({ drawing, view, room, onMove }: { drawing: Drawing; view: View; room: { width: number; height: number }; onMove: (x: number, y: number) => void }) {
  const zoom = Math.min(MAP.width / drawing.width, MAP.height / drawing.height)
  const to = (e: PointerEvent<SVGSVGElement>) => {
    const at = e.currentTarget.getBoundingClientRect()
    onMove((e.clientX - at.left) / zoom, (e.clientY - at.top) / zoom)
  }
  const nodes = useMemo(() => [...drawing.places].map(([key, { x, y, width, height }]) => <rect key={key} x={x} y={y} width={width} height={height} />), [drawing])
  return (
    <svg className="canvas-map" aria-hidden width={drawing.width * zoom} height={drawing.height * zoom} viewBox={`0 0 ${drawing.width} ${drawing.height}`}
      onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); to(e) }} onPointerMove={(e) => { if (e.buttons) to(e) }}>
      {nodes}
      <rect className="sight" x={-view.x / view.zoom} y={-view.y / view.zoom} width={room.width / view.zoom} height={room.height / view.zoom} />
    </svg>
  )
}
