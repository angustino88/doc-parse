import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { call } from './api'
import type { Hub } from './Arxml'
import { type ArxmlChange, arxmlPath, lastOf } from './arxml'
import { useWriter } from './ArxmlSave'
import { canKeep } from './local'
import { Loading } from './Muncher'
import { Dialog, ErrorText, fileName, number, plural, STATES } from './ui'

/** What was changed here and is not in the project yet, with the way to the PC. */
export function ArxmlChanges({ hub }: { hub: Hub }) {
  const { project, data, key, changed, edit } = hub
  const path = arxmlPath(project.id)
  const [asking, setAsking] = useState(false)
  const found = useQuery({ queryKey: [...key, 'changes', data.print], queryFn: () => call<{ changes: ArxmlChange[]; total: number }>(`${path}/changes`) })
  const act = useMutation({ mutationFn: ({ what, body }: { what: string; body: unknown }) => call(`${path}/${what}`, 'POST', body), onSettled: changed })
  const writer = useWriter(hub)
  const { files } = writer
  const conflicts = files.filter((f) => f.state === 'conflict')
  if (!files.length) {
    return <div className="page"><h1>Changed here</h1><p className="muted">Nothing. All ARXML files are as on the PC when they were loaded.</p></div>
  }
  return (
    <div className="page">
      <h1>Changed here</h1>
      <p className="muted">{plural(files.length, 'file')} {files.length === 1 ? 'is' : 'are'} not in the project yet. Save {files.length === 1 ? 'it' : 'them'} to your PC, generate the code with your build tool, and click <strong>Refresh</strong> at the top.</p>
      {conflicts.map((f) => (
        <div key={f.path} className="access-requests">
          <p><strong className="wrap">{f.path}</strong> was changed here, and it is another one on the PC now too. Both cannot be put together, so choose which one counts. The list below shows how the one here is different from the one on the PC.</p>
          {edit && <div className="buttons">
            <button disabled={act.isPending} onClick={() => act.mutate({ what: 'keep', body: { path: f.path } })}>The one here</button>
            <button disabled={act.isPending} onClick={() => act.mutate({ what: 'discard', body: { path: f.path } })}>The one on the PC</button>
          </div>}
        </div>
      ))}
      {edit && (
        <div className="buttons">
          {canKeep() && <button className="primary" disabled={writer.busy || !!conflicts.length} onClick={() => void writer.write()}>{writer.busy ? 'Writing…' : writer.state === 'saved' ? 'Save again' : 'Save to my PC'}</button>}
          <button className={canKeep() ? '' : 'primary'} onClick={writer.download}>Download as ZIP</button>
          <button className="quiet" onClick={() => setAsking(true)}>Discard all</button>
          {writer.state === 'saved' && <span className="good">✓ Written to your folder</span>}
        </div>
      )}
      <ErrorText error={writer.error ?? act.error ?? found.error} />
      {found.isPending ? <Loading small text="Comparing the files" /> : found.data && <ChangeList changes={found.data.changes} total={found.data.total} hub={hub} />}
      {data.steps.length > 0 && (
        <>
          <h2>Steps</h2>
          <table className="plain">
            <tbody>{data.steps.map((step, i) => (
              <tr key={step.id}>
                <td className="wrap">{step.text}</td><td className="muted">{step.by}</td><td className="muted">{new Date(step.at).toLocaleString()}</td>
                <td className="right">{edit && i === 0 && <button disabled={act.isPending} onClick={() => act.mutate({ what: 'undo', body: { step: step.id } })}>Take back</button>}</td>
              </tr>
            ))}</tbody>
          </table>
        </>
      )}
      {asking && (
        <Dialog title="Discard all changes?" onClose={() => setAsking(false)}>
          <p>{plural(files.length, 'file')} will be as {files.length === 1 ? 'it was' : 'they were'} when {files.length === 1 ? 'it was' : 'they were'} loaded. This cannot be taken back.</p>
          <div className="buttons"><button className="danger" onClick={() => { setAsking(false); act.mutate({ what: 'discard', body: { path: '' } }) }}>Discard</button><button onClick={() => setAsking(false)}>Cancel</button></div>
        </Dialog>
      )}
    </div>
  )
}

const FEW = 60

export function ChangeList({ changes, total, hub }: { changes: ArxmlChange[]; total: number; hub: Hub }) {
  const [most, setMost] = useState(FEW)
  if (!changes.length) return <p className="empty">No value is different.</p>
  return (
    <>
      <table className="plain arxml-changes">
        <thead><tr><th>Container</th><th>What</th><th>File</th></tr></thead>
        <tbody>{changes.slice(0, most).map((c, i) => (
          <tr key={i}>
            <td>
              <span className={`chip ${c.state}`}>{STATES[c.state]}</span>{' '}
              {c.state === 'changed' ? <a href={hub.link('table', { kind: c.kind, at: c.path })}>{c.name}</a> : <strong>{c.name}</strong>}
              {c.to && <> is now <strong>{c.to}</strong></>}
              <div className="muted small">{lastOf(c.kind)}{c.inside > 0 && `, with ${plural(c.inside, 'container')} in it`}</div>
            </td>
            <td><dl className="values">{c.values.map((v) => <div key={v.column}><dt>{v.column}</dt><dd><Values {...v} /></dd></div>)}</dl></td>
            <td className="muted" title={c.file}>{fileName(c.file)}</td>
          </tr>
        ))}</tbody>
      </table>
      {changes.length > most && <button onClick={() => setMost(changes.length)}>Show {number(changes.length - most)} more</button>}
      {total > changes.length && most >= changes.length && <p className="muted small">{number(total - changes.length)} more are not in this list.</p>}
    </>
  )
}

/** Of a long list, only what comes and goes. */
function Values({ a, b }: { a: string[]; b: string[] }) {
  if (a.length < 2 && b.length < 2) {
    return <>{a.length > 0 && <del>{a[0] || '(empty)'}</del>}{a.length > 0 && b.length > 0 && ' → '}{b.length > 0 && <span>{b[0] || '(empty)'}</span>}{!b.length && <span className="muted"> removed</span>}</>
  }
  const gone = a.filter((v) => !b.includes(v)), come = b.filter((v) => !a.includes(v))
  if (!gone.length && !come.length) return <span className="muted">Another order</span>
  return <>{gone.map((v, i) => <div key={`-${i}`}>− <del>{v}</del></div>)}{come.map((v, i) => <div key={`+${i}`}>+ {v}</div>)}</>
}
