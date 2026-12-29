import { useMutation, useQuery } from '@tanstack/react-query'
import { type FormEvent, type ReactNode, useState } from 'react'
import { call, search } from './api'
import type { Hub } from './Arxml'
import { type Action, type ArxmlColumn, type ArxmlContainer, type ArxmlRow, arxmlPath, changeArxml, lastOf, linesOf, type Plan, type Rows } from './arxml'
import { Field } from './ArxmlEditor'
import { go } from './route'
import { Dialog, ErrorText, number, plural } from './ui'

/** Does it, and stays open with what there is to say about it. */
function useChange(hub: Hub, onDone: (plan: Plan) => void) {
  const [notes, setNotes] = useState<string[]>([])
  const run = useMutation({
    mutationFn: ({ action, rows, more }: { action: Action; rows: ArxmlRow[]; more: Record<string, unknown> }) => changeArxml(hub.project.id, action, rows, hub.scope, more),
    onSuccess: async (plan) => {
      await hub.changed()
      if (plan.notes.length) setNotes(plan.notes)
      else onDone(plan)
    },
    onError: () => void hub.changed(),
  })
  return { run, notes }
}

function Notes({ notes, children }: { notes: string[]; children: ReactNode }) {
  if (!notes.length) return children
  return <><p><strong className="good">✓ Done.</strong> But look at this:</p>{notes.map((note) => <p key={note} className="warned small wrap">{note}</p>)}</>
}

const useContainer = (hub: Hub, row: ArxmlRow | undefined) => useQuery({
  queryKey: [...hub.key, 'container', row?.path, row?.file],
  queryFn: () => call<ArxmlContainer>(`${arxmlPath(hub.project.id)}/container${search({ path: row!.path, file: row!.file, scope: hub.scope })}`),
  enabled: !!row,
})

export function CopyDialog({ hub, row, action, onClose }: { hub: Hub; row: ArxmlRow; action: 'copy' | 'rename'; onClose: () => void }) {
  const [name, setName] = useState(row.name)
  const about = useContainer(hub, action === 'rename' ? row : undefined)
  const { run, notes } = useChange(hub, () => {
    onClose()
    go(hub.link('table', { kind: row.kind, at: `${row.path.slice(0, row.path.lastIndexOf('/'))}/${name.trim()}`, file: row.file }))
  })
  const submit = (e: FormEvent) => { e.preventDefault(); run.mutate({ action, rows: [row], more: { name: name.trim() } }) }
  return (
    <Dialog title={action === 'copy' ? `Copy ${row.name}` : `Another name for ${row.name}`} onClose={onClose}>
      <Notes notes={notes}>
        <form className="name-form" onSubmit={submit}>
          <label>New name<input autoFocus value={name} onChange={(e) => setName(e.target.value)} onFocus={(e) => e.target.select()} spellCheck={false} /></label>
          {action === 'copy'
            ? <p className="muted small">With all its values{row.inside > 0 && ` and the ${plural(row.inside, 'container')} in it`}. Nothing refers to the copy yet, and IDs that must be there only once have to be changed.</p>
            : about.data && <p className="muted small">{about.data.uses_total ? `${plural(about.data.uses_total, 'reference')} to it ${about.data.uses_total === 1 ? 'changes' : 'change'} too.` : 'Nothing in these files refers to it.'} {hub.scope && `Only in ${hub.scope}.`} Code that somebody wrote by hand can use the old name.</p>}
          <div className="buttons"><button className="primary" disabled={run.isPending || !name.trim() || name.trim() === row.name}>{action === 'copy' ? 'Copy' : 'Rename'}</button><button type="button" onClick={onClose}>Cancel</button></div>
        </form>
      </Notes>
      <ErrorText error={run.error} />
    </Dialog>
  )
}

export function DeleteDialog({ hub, rows, onClose, onDone = onClose }: { hub: Hub; rows: ArxmlRow[]; onClose: () => void; onDone?: () => void }) {
  const [references, setReferences] = useState(true)
  const one = rows.length === 1 ? rows[0] : undefined
  const about = useContainer(hub, one)
  const { run, notes } = useChange(hub, onDone)
  return (
    <Dialog title={one ? `Delete ${one.name}?` : `Delete ${number(rows.length)} containers?`} onClose={onClose}>
      <Notes notes={notes}>
        {one && about.data && (
          <p>{about.data.uses_total ? <>{plural(about.data.uses_total, 'reference')} {about.data.uses_total === 1 ? 'goes' : 'go'} to it: {[...new Set(about.data.uses.map((u) => lastOf(u.path)))].slice(0, 6).join(', ')}{about.data.uses_total > 6 && ' and more'}.</> : 'Nothing in these files refers to it.'}
            {about.data.others.length > 0 && ` Another part of it is in ${about.data.others.map(lastOf).join(', ')}, and stays there.`}</p>
        )}
        {(!one || !!about.data?.uses_total) && <label className="check"><input type="checkbox" checked={references} onChange={(e) => setReferences(e.target.checked)} />Also delete the values that refer to {one ? 'it' : 'them'}</label>}
        <p className="muted small">You can take this back under “Changed here”.</p>
        <div className="buttons"><button className="danger" disabled={run.isPending} onClick={() => run.mutate({ action: 'delete', rows, more: { references } })}>Delete</button><button onClick={onClose}>Cancel</button></div>
      </Notes>
      <ErrorText error={run.error} />
    </Dialog>
  )
}

export function SetDialog({ hub, rows, columns, onClose }: { hub: Hub; rows: ArxmlRow[]; columns: ArxmlColumn[]; onClose: () => void }) {
  const [name, setName] = useState('')
  const [text, setText] = useState('')
  const column = columns.find((c) => c.name === name)
  const { run, notes } = useChange(hub, onClose)
  const values = linesOf(text)
  return (
    <Dialog title={`Set a value in ${plural(rows.length, 'container')}`} onClose={onClose}>
      <Notes notes={notes}>
        <label className="name-form">Which one
          <select autoFocus value={name} onChange={(e) => { setName(e.target.value); setText('') }}><option value="">Choose a parameter</option>{columns.filter((c) => c.used).map((c) => <option key={c.name}>{c.name}</option>)}
            {columns.some((c) => !c.used) && <optgroup label="Not used yet">{columns.filter((c) => !c.used).map((c) => <option key={c.name}>{c.name}</option>)}</optgroup>}</select>
        </label>
        {column && (
          <div className="value-body">
            <Field key={name} hub={hub} kind={rows[0]!.kind} column={column} many={column.many} text={text} onText={setText} />
            <div className="buttons">
              <button className={values.length ? 'primary' : 'danger'} disabled={run.isPending} onClick={() => run.mutate({ action: 'set', rows, more: { values: { [name]: values } } })}>{values.length ? 'Set it in all of them' : 'Delete the value in all of them'}</button>
              <button onClick={onClose}>Cancel</button>
            </div>
          </div>
        )}
      </Notes>
      <ErrorText error={run.error} />
    </Dialog>
  )
}

/** `parent` is known if somebody is at its details. */
export function NewDialog({ hub, kind, parentKind, parent, onClose }: { hub: Hub; kind: string; parentKind: string; parent?: ArxmlRow; onClose: () => void }) {
  const [name, setName] = useState('')
  const [at, setAt] = useState(0)
  const parents = useQuery({
    queryKey: [...hub.key, 'rows', parentKind, 'parents'],
    queryFn: () => call<Rows>(`${arxmlPath(hub.project.id)}/rows${search({ kind: parentKind, scope: hub.scope, limit: 1000 })}`),
    enabled: !parent,
  })
  const possible = parent ? [parent] : (parents.data?.rows ?? [])
  const chosen = possible[at]
  const { run, notes } = useChange(hub, () => {
    onClose()
    go(hub.link('table', { kind, at: `${chosen!.path}/${name.trim()}`, file: chosen!.file }))
  })
  const submit = (e: FormEvent) => { e.preventDefault(); if (chosen) run.mutate({ action: 'new', rows: [chosen], more: { kind, name: name.trim() } }) }
  return (
    <Dialog title={`New ${lastOf(kind)}`} onClose={onClose}>
      <Notes notes={notes}>
        <form className="name-form" onSubmit={submit}>
          <label>Name<input autoFocus value={name} onChange={(e) => setName(e.target.value)} spellCheck={false} /></label>
          {possible.length > 1 && <label>In<select value={at} onChange={(e) => setAt(Number(e.target.value))}>{possible.map((p, i) => <option key={i} value={i}>{p.path}{possible.some((o) => o !== p && o.path === p.path) ? ` (${p.file})` : ''}</option>)}</select></label>}
          <p className="muted small">It has no values at first. If one is there that is similar, copy that one instead.</p>
          <div className="buttons"><button className="primary" disabled={run.isPending || !name.trim() || !chosen}>Create</button><button type="button" onClick={onClose}>Cancel</button></div>
        </form>
      </Notes>
      <ErrorText error={run.error ?? parents.error} />
    </Dialog>
  )
}
