import { type FocusEvent, type PointerEvent, type ReactNode, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { Drawing } from './graph'

const [SMALLEST, LARGEST] = [0.1, 2.5]
const EDGE = 24

interface View { x: number; y: number; zoom: number }

/** A drawing to move with the mouse and to zoom with the wheel. `keep` stays where it is when something is added around it. */
export function Canvas({ drawing, keep, lit, label, children }: { drawing: Drawing; keep: string; lit: string; label: string; children: (key: string) => ReactNode }) {
  const box = useRef<HTMLDivElement>(null)
  const [view, setView] = useState<View>({ x: 0, y: 0, zoom: 1 })
  const [moving, setMoving] = useState(false)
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
  const inside = useMemo(() => (
    <>
      <svg width={1} height={1} aria-hidden>
        <defs>
          {['arrow', 'arrow-lit'].map((id) => <marker key={id} id={id} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M0 0 8 4 0 8z" /></marker>)}
        </defs>
        {[...drawing.lines].sort((a, b) => Number(touches(a, lit)) - Number(touches(b, lit))).map((line) => (
          <path key={`${line.from} ${line.to}`} className={touches(line, lit) ? 'line-lit' : 'line'} d={line.path} markerEnd={`url(#arrow${touches(line, lit) ? '-lit' : ''})`} />
        ))}
      </svg>
      {[...drawing.places].map(([key, { x, y, width, height }]) => <div key={key} className="canvas-node" style={{ width, height, transform: `translate(${x}px, ${y}px)` }}>{children(key)}</div>)}
      {drawing.lines.filter((line) => line.label && touches(line, lit)).map((line) => (
        <span key={`${line.from} ${line.to}`} className="line-label" style={{ transform: `translate(${line.middle.x}px, ${line.middle.y}px) translate(-50%, -50%)` }}>{line.label}</span>
      ))}
    </>
  ), [drawing, lit, children])
  const transform = `translate(${view.x}px, ${view.y}px) scale(${view.zoom})`
  return (
    <div className="canvas-box">
      <div ref={box} className={`canvas${moving ? ' moving' : ''}`} role="group" aria-label={label} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
        <div className="canvas-inside" style={{ transform }} onFocus={focus}>
          {inside}
        </div>
      </div>
      <div className="canvas-tools">
        <button aria-label="Larger" title="Larger" onClick={() => zoomAt(1.25)}>+</button>
        <button aria-label="Smaller" title="Smaller" onClick={() => zoomAt(0.8)}>−</button>
        <button onClick={fit}>Show all</button>
      </div>
    </div>
  )
}

const touches = (line: { from: string; to: string }, key: string) => line.from === key || line.to === key
