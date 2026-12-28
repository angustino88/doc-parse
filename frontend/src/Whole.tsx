import { useEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { CopyButton, plural, TextLink } from './ui'

/** All that a cell has, if the table has no room for it. */
export interface WholeCell { anchor: HTMLElement; column: string; row: string; lines: { text: string; to?: string }[] }

const WIDTH = 480
const GAP = 6
const EDGE = 8

/** Next to its cell, to read, to select and to copy. A tooltip can only be read, and the browser cuts off a long one. */
export function Whole({ cell, onClose }: { cell: WholeCell; onClose: () => void }) {
  const box = useRef<HTMLDivElement>(null)
  const { anchor, column, row, lines } = cell
  const close = useRef(onClose)
  close.current = onClose
  useEffect(() => {
    box.current?.focus({ preventScroll: true })
    const outside = (e: Event) => { if (!box.current?.contains(e.target as Node) && !anchor.contains(e.target as Node)) close.current() }
    const scrolled = (e: Event) => { if (!box.current?.contains(e.target as Node)) close.current() } // its cell is somewhere else now
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') { close.current(); anchor.focus() } }
    const gone = () => close.current()
    addEventListener('pointerdown', outside)
    addEventListener('scroll', scrolled, true)
    addEventListener('keydown', key)
    addEventListener('resize', gone)
    addEventListener('hashchange', gone)
    return () => {
      removeEventListener('pointerdown', outside)
      removeEventListener('scroll', scrolled, true)
      removeEventListener('keydown', key)
      removeEventListener('resize', gone)
      removeEventListener('hashchange', gone)
    }
  }, [anchor])

  const at = (anchor.parentElement ?? anchor).getBoundingClientRect()
  const width = Math.min(WIDTH, innerWidth - 2 * EDGE)
  const below = innerHeight - at.bottom - GAP - EDGE
  const above = at.top - GAP - EDGE
  const place = below >= 280 || below >= above ? { top: at.bottom + GAP, maxHeight: below } : { bottom: innerHeight - at.top + GAP, maxHeight: above }
  return createPortal(
    <div ref={box} className="whole" role="dialog" aria-label={`${column} of ${row}`} tabIndex={-1} style={{ ...place, width, left: Math.max(EDGE, Math.min(at.left, innerWidth - width - EDGE)) }}>
      <div className="whole-head">
        <div className="whole-title"><strong className="wrap">{column}</strong><span className="muted small wrap">{row}{lines.length > 1 && `, ${plural(lines.length, 'entry', 'entries')}`}</span></div>
        <CopyButton text={lines.map((l) => l.text).join('\n')} label={lines.length > 1 ? 'Copy all' : 'Copy'} />
        <button className="quiet" onClick={() => { onClose(); anchor.focus() }}>Close</button>
      </div>
      <ul>{lines.map(({ text, to }, i) => <li key={i}>{to ? <TextLink to={to}>{text}</TextLink> : text}</li>)}</ul>
    </div>, document.body)
}
