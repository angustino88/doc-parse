import { Fragment, type ReactNode, useEffect, useRef, useState } from 'react'

export { number, plural } from './format'
export const message = (error: unknown) => (error instanceof Error ? error.message : String(error))
export const fileName = (path: string) => path.slice(path.lastIndexOf('/') + 1)

export const STATES = { changed: 'Changed', renamed: 'Renamed', new: 'New', gone: 'Gone' } as const

/** A long name that breaks between its words, and not in the middle of one. A copy of it stays the same. */
export function Breakable({ text }: { text: string }) {
  return text.split(/(?<=[_.])(?=[^_.])|(?<=[a-z\d])(?=[A-Z])/).map((part, i) => <Fragment key={i}>{i > 0 && <wbr />}{part}</Fragment>)
}

/** A link with a text that can be selected with the mouse, as any other text. */
export function TextLink({ to, children }: { to: string; children: ReactNode }) {
  return <a href={to} draggable={false} onClick={(e) => { if (getSelection()?.toString()) e.preventDefault() }}>{children}</a>
}

/** Browsers only have a clipboard with HTTPS or on localhost. `near` is for the old way: in a dialog, nothing outside of it can be selected. */
export async function copyText(text: string, near: HTMLElement): Promise<boolean> {
  try { await navigator.clipboard.writeText(text); return true } catch { /* the old way */ }
  const field = document.createElement('textarea')
  field.value = text
  field.style.cssText = 'position: fixed; top: 0; left: 0; opacity: 0'
  near.after(field)
  field.select()
  const done = document.execCommand('copy')
  field.remove()
  near.focus({ preventScroll: true })
  return done
}

export function CopyButton({ text, label, className }: { text: string; label: string; className?: string }) {
  const [said, setSaid] = useState('')
  useEffect(() => {
    if (!said) return
    const timer = setTimeout(() => setSaid(''), 2000)
    return () => clearTimeout(timer)
  }, [said])
  const copy = async (button: HTMLElement) => setSaid((await copyText(text, button)) ? 'Copied' : 'The browser did not allow it')
  return <button type="button" className={className} onClick={(e) => void copy(e.currentTarget)}><span aria-live="polite">{said || label}</span></button>
}

export function ErrorText({ error }: { error: unknown }) {
  return error ? <p className="error-text" role="alert">{message(error)}</p> : null
}

const CHECKS = { ok: ['good', '✓', 'Passed'], failed: ['bad', '✕', 'Failed'], skipped: ['quiet', '–', 'Not possible'] } as const
export function State({ state }: { state: keyof typeof CHECKS }) {
  const [look, sign, word] = CHECKS[state]
  return <span className={`state ${look}`}><span aria-hidden>{sign}</span>{word}</span>
}

function theme(): 'dark' | 'light' {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'
}
document.documentElement.dataset.theme =
  localStorage.getItem('theme') ?? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')

export function ThemeButton() {
  const [current, set] = useState(theme)
  const next = current === 'dark' ? 'light' : 'dark'
  return (
    <button className="quiet" onClick={() => { document.documentElement.dataset.theme = next; localStorage.setItem('theme', next); set(next) }}>
      {next === 'dark' ? 'Dark' : 'Light'}
    </button>
  )
}

/** Tells the text only after a short rest, so that not each letter asks the server. */
export function SearchField({ value, onChange, label, wait = 200 }: { value: string; onChange: (text: string) => void; label: string; wait?: number }) {
  const [text, setText] = useState(value)
  const last = useRef(value)
  const tell = useRef(onChange)
  tell.current = onChange
  useEffect(() => {
    if (value !== last.current) { last.current = value; setText(value) } // changed from outside
  }, [value])
  useEffect(() => {
    if (text === last.current) return
    const timer = setTimeout(() => { last.current = text; tell.current(text) }, wait)
    return () => clearTimeout(timer)
  }, [text, wait])
  return <input type="search" aria-label={label} placeholder={label} value={text} onChange={(e) => setText(e.target.value)} />
}

export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [])
  return (
    <dialog ref={ref} className={wide ? 'wide' : ''} aria-label={title} onCancel={(e) => { e.preventDefault(); onClose() }}
      onMouseDown={(e) => { if (e.target === ref.current) onClose() }}>
      <div className="dialog-body">
        <div className="dialog-head"><h2>{title}</h2><button className="quiet" onClick={onClose}>Close</button></div>
        {children}
      </div>
    </dialog>
  )
}

/** A panel below its button. A click outside or Esc closes it. */
export function Popup({ open, onClose, button, children }: { open: boolean; onClose: () => void; button: ReactNode; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null)
  const close = useRef(onClose)
  close.current = onClose
  useEffect(() => {
    if (!open) return
    const outside = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) close.current() }
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') close.current() }
    addEventListener('pointerdown', outside)
    addEventListener('keydown', key)
    return () => { removeEventListener('pointerdown', outside); removeEventListener('keydown', key) }
  }, [open])
  return <div className="popup-anchor" ref={box}>{button}{open && <div className="popup">{children}</div>}</div>
}

/** Drawn, because the font has no arrows: those of another font are too wide and touch the next word. */
export const Arrow = ({ back, label }: { back?: boolean; label?: string }) => (
  <svg className="arrow" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" role={label && 'img'} aria-label={label} aria-hidden={!label || undefined}>
    <path d={back ? 'M13 8H3M7 4 3 8l4 4' : 'M3 8h10M9 4l4 4-4 4'} />
  </svg>
)
