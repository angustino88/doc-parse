import { useQuery } from '@tanstack/react-query'
import { useCallback, useState } from 'react'
import { call, search } from './api'
import type { Hub } from './Arxml'
import { type ArxmlContainer, arxmlPath, lastOf, shownValue } from './arxml'
import { CopyDialog, DeleteDialog, NewDialog } from './ArxmlDialogs'
import { type Cell, ValueEditor } from './ArxmlEditor'
import { Loading } from './Muncher'
import { ErrorText, fileName, number, plural } from './ui'

/** One container: all its values, what is in it, and what refers to it. */
export function ArxmlDetails({ hub, path, file, onClose }: { hub: Hub; path: string; file: string; onClose: () => void }) {
  const found = useQuery({
    queryKey: [...hub.key, 'container', path, file],
    queryFn: () => call<ArxmlContainer>(`${arxmlPath(hub.project.id)}/container${search({ path, file, scope: hub.scope })}`),
  })
  const [cell, setCell] = useState<Cell | null>(null)
  const closeCell = useCallback(() => setCell(null), [])
  const [dialog, setDialog] = useState('')
  const [more, setMore] = useState(false)
  if (!found.data) return <aside className="details">{found.error ? <><ErrorText error={found.error} /><button onClick={onClose}>Close</button></> : <Loading small text="Opening the container" />}</aside>
  const row = found.data
  const set = row.columns.filter((c) => row.values[c.name]), unset = row.columns.filter((c) => !row.values[c.name])
  const known = new Set(hub.data.kinds.map((k) => k.kind))
  const here = row.possible.filter((k) => known.has(k)), fresh = row.possible.filter((k) => !known.has(k))
  const canMove = hub.edit && !row.module
  return (
    <aside className="details arxml-details" aria-label="Details of the container">
      <div className="line"><h2 className="wrap">{row.name}</h2><span className="spacer" /><button className="quiet" onClick={onClose}>Close</button></div>
      <p className="muted small wrap">{row.path}<br />{fileName(row.file)}</p>
      {row.about && <p className="wrap">{row.about}</p>}
      {row.others.length > 0 && <p className="warned small">Another part of it is in {row.others.map(fileName).join(', ')}.</p>}
      {canMove && <div className="buttons"><button onClick={() => setDialog('rename')}>Rename</button><button onClick={() => setDialog('copy')}>Copy</button><button onClick={() => setDialog('delete')}>Delete</button></div>}
      <dl>
        {[...set, ...(more ? unset : [])].map((c) => (
          <div key={c.name}>
            <dt>{c.name}{row.changed.includes(c.name) && <span className="chip changed">Changed</span>}</dt>
            <dd>
              <button className="cell" onClick={(e) => setCell({ anchor: e.currentTarget, row, column: c })}><span className="wrap">{shownValue(c, row.values[c.name]) || <span className="muted">{row.values[c.name] ? '(empty)' : 'Not set'}</span>}</span></button>
              {c.reference && row.values[c.name]?.map((to) => <Target key={to} hub={hub} path={to} />)}
            </dd>
          </div>
        ))}
      </dl>
      {unset.length > 0 && <button className="quiet" onClick={() => setMore(!more)}>{more ? 'Only those that are set' : `${plural(unset.length, 'parameter')} not set`}</button>}
      <div className="connections">
        {row.parent && <p>In <a href={hub.link('table', { kind: row.parent_kind, at: row.parent, file: row.file })}>{lastOf(row.parent)}</a></p>}
        {row.children.length > 0 && <><h3>In it</h3><ul>{row.children.map((c) => <li key={c.kind}><a href={hub.link('table', { kind: c.kind, under: row.path })}>{lastOf(c.kind)}</a> <span className="muted">{number(c.count)}</span></li>)}</ul></>}
        {hub.edit && row.possible.length > 0 && (
          <select aria-label="Add a container" value="" onChange={(e) => setDialog(e.target.value)}><option value="">Add a container…</option>
            {here.map((k) => <option key={k} value={k}>{lastOf(k)}</option>)}
            {fresh.length > 0 && <optgroup label="Not used yet">{fresh.map((k) => <option key={k} value={k}>{lastOf(k)}</option>)}</optgroup>}
          </select>
        )}
        <h3>Used by</h3>
        {row.uses_total ? <ul>{row.uses.slice(0, 30).map((u, i) => <li key={i}>{u.path ? <a href={hub.link('table', { kind: u.kind, at: u.path, file: u.file })}>{lastOf(u.path)}</a> : fileName(u.file)} <span className="muted small">{u.column}</span></li>)}</ul> : <p className="muted">Nothing in these files refers to it.</p>}
        {row.uses_total > 30 && <p className="muted small">{number(row.uses_total - 30)} more</p>}
      </div>
      {cell && <ValueEditor key={cell.column.name} hub={hub} cell={cell} onClose={closeCell} />}
      {(dialog === 'copy' || dialog === 'rename') && <CopyDialog hub={hub} row={row} action={dialog} onClose={() => setDialog('')} />}
      {dialog === 'delete' && <DeleteDialog hub={hub} rows={[row]} onClose={() => setDialog('')} onDone={onClose} />}
      {dialog.includes('/') && <NewDialog hub={hub} kind={dialog} parentKind={row.kind} parent={row} onClose={() => setDialog('')} />}
    </aside>
  )
}

/** Only a way to it if it is in these files. */
function Target({ hub, path }: { hub: Hub; path: string }) {
  const found = useQuery({
    queryKey: [...hub.key, 'container', path, ''],
    queryFn: () => call<ArxmlContainer>(`${arxmlPath(hub.project.id)}/container${search({ path, scope: hub.scope })}`).catch(() => null),
  })
  if (found.data === undefined) return null
  return found.data ? <a className="target small" href={hub.link('table', { kind: found.data.kind, at: path, file: found.data.file })}>Open {lastOf(path)}</a> : <span className="target small warned">Not in these files: {path}</span>
}
