import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { call, search } from './api'
import type { Hub } from './Arxml'
import { type ArxmlColumn, type ArxmlRow, arxmlPath, changeArxml, hasBreak, lastOf, linesOf, releaseNote } from './arxml'
import { ErrorText } from './ui'

export interface Cell { anchor: HTMLElement; row: ArxmlRow; column: ArxmlColumn }

const WIDTH = 460
const EDGE = 8

/** Next to its cell, to change its value. A list has one value in each line. */
export function ValueEditor({ hub, cell, onClose }: { hub: Hub; cell: Cell; onClose: () => void }) {
  const { anchor, row, column } = cell
  const values = row.values[column.name]
  const [text, setText] = useState((values ?? []).join('\n'))
  const [said, setSaid] = useState<string[]>([])
  const box = useRef<HTMLDivElement>(null)
  const fixed = !hub.edit || row.fixed.includes(column.name) || hasBreak(values ?? [])
  const save = useMutation({
    mutationFn: (texts: string[]) => changeArxml(hub.project.id, 'set', [row], hub.scope, { values: { [column.name]: texts } }),
    onSuccess: async (plan) => {
      await hub.changed()
      if (plan.notes.length) setSaid(plan.notes)
      else { onClose(); anchor.focus() }
    },
    onError: () => void hub.changed(), // somebody else could have been faster
  })
  const old = (values ?? []).join('\n')
  const same = text === old || linesOf(text).join('\n') === old
  const submit = () => { if (fixed || same) onClose(); else save.mutate(linesOf(text)) }

  // A click outside does not close it when something was typed, or it would be lost
  const state = useRef({ same, onClose })
  state.current = { same, onClose }
  useEffect(() => {
    box.current?.querySelector<HTMLElement>('textarea, select')?.focus({ preventScroll: true })
    const outside = (e: Event) => { if (state.current.same && !box.current?.contains(e.target as Node) && !anchor.contains(e.target as Node)) state.current.onClose() }
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') { state.current.onClose(); anchor.focus() } }
    addEventListener('pointerdown', outside)
    addEventListener('keydown', key)
    return () => { removeEventListener('pointerdown', outside); removeEventListener('keydown', key) }
  }, [anchor])

  const [at] = useState(() => (anchor.parentElement ?? anchor).getBoundingClientRect())
  const width = Math.min(WIDTH, innerWidth - 2 * EDGE)
  const below = innerHeight - at.bottom - 2 * EDGE, above = at.top - 2 * EDGE
  const place = below >= 320 || below >= above ? { top: at.bottom + 4, maxHeight: below } : { bottom: innerHeight - at.top + 4, maxHeight: above }
  return createPortal(
    <div ref={box} className="whole value-editor" role="dialog" aria-label={`${column.name} of ${row.name}`} style={{ ...place, width, left: Math.max(EDGE, Math.min(at.left, innerWidth - width - EDGE)) }}>
      <div className="whole-head">
        <div className="whole-title"><strong className="wrap">{column.name}</strong><span className="muted small wrap">{row.name}</span></div>
        <button className="quiet" onClick={onClose}>Close</button>
      </div>
      <div className="value-body">
        {said.length > 0 ? <><p><strong className="good">✓ Changed.</strong> But look at this:</p>{said.map((note) => <p key={note} className="warned small wrap">{note}</p>)}</> : (
          <>
            {!column.used && <p className="muted small">AUTOSAR has this{column.release && ` (${releaseNote(column.release)})`}, but nothing in your files yet. Look if your build tool knows it.</p>}
            <Field hub={hub} kind={row.kind} column={column} many={column.many || (values?.length ?? 0) > 1} text={text} onText={setText} onDone={submit} fixed={fixed} />
            {hub.edit && fixed && <p className="muted small">This value has several parts, so it can only be changed in the file.</p>}
            {!fixed && (
              <div className="buttons">
                <button className="primary" disabled={same || save.isPending} onClick={submit}>{!linesOf(text).length && values ? 'Delete the value' : 'Change'}</button>
                {values && !same && <button onClick={() => setText(old)}>As before</button>}
                {values && same && <button className="quiet" onClick={() => setText('')}>No value</button>}
              </div>
            )}
          </>
        )}
        <ErrorText error={save.error} />
      </div>
    </div>, document.body)
}

/** For one value: a choice, a line, or several lines, and for a reference what it can go to. */
export function Field({ hub, kind, column, many, text, onText, onDone, fixed }: {
  hub: Hub; kind: string; column: ArxmlColumn; many: boolean; text: string; onText: (text: string) => void; onDone?: () => void; fixed?: boolean
}) {
  const boolean = column.type === 'ECUC-BOOLEAN-PARAM-DEF'
  const choices = boolean && /^[01]$/.test(text) ? ['1', '0'] : column.choices
  if (!many && choices.length > 0 && !fixed) {
    return (
      <>
        <div className="choices" role="group" aria-label={column.name}>
          {[...new Set([...choices, ...(text && boolean ? [text] : [])])].map((choice) => <button key={choice} aria-pressed={text === choice} onClick={() => onText(choice)}>{choice}</button>)}
        </div>
        {!boolean && <label className="other">Or another one that your tool knows<input value={text} onChange={(e) => onText(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') onDone?.() }} /></label>}
      </>
    )
  }
  return (
    <>
      <textarea aria-label={column.name} readOnly={fixed} spellCheck={false} rows={many ? Math.min(10, Math.max(3, text.split('\n').length + 1)) : column.reference ? 2 : 1} value={text}
        onChange={(e) => onText(many ? e.target.value : e.target.value.replace(/\n/g, ''))}
        onKeyDown={(e) => { if (e.key === 'Enter' && (!many || e.ctrlKey || e.metaKey)) { e.preventDefault(); onDone?.() } }} />
      {many && !fixed && <p className="muted small">One value in each line. Ctrl Enter changes it.</p>}
      {column.reference && !fixed && <Targets hub={hub} kind={kind} column={column} now={linesOf(text)} onChoose={(path) => onText(many ? [...linesOf(text), path].join('\n') : path)} />}
    </>
  )
}

function Targets({ hub, kind, column, now, onChoose }: { hub: Hub; kind: string; column: ArxmlColumn; now: string[]; onChoose: (path: string) => void }) {
  const [q, setQ] = useState('')
  const found = useQuery({
    queryKey: [...hub.key, 'targets', kind, column.name, q],
    queryFn: () => call<string[]>(`${arxmlPath(hub.project.id)}/targets${search({ kind, column: column.name, scope: hub.scope, q })}`),
    placeholderData: (before) => before,
  })
  const others = (found.data ?? []).filter((path) => !now.includes(path))
  return (
    <div className="targets">
      <input type="search" aria-label="Find what it can go to" placeholder="Find what it can go to" value={q} onChange={(e) => setQ(e.target.value)} />
      <ul>{others.map((path) => <li key={path}><button className="link" title={path} onClick={() => onChoose(path)}>{lastOf(path)}</button></li>)}</ul>
      {found.data && !others.length && <p className="muted small">Nothing else has this name.</p>}
    </div>
  )
}
