import { useMutation, useQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { call, search } from './api'
import type { Hub } from './Arxml'
import { arxmlAddress, arxmlPath, type FaultPlan, give } from './arxml'
import { ChangeList } from './ArxmlChanges'
import { Loading } from './Muncher'
import { ErrorText, plural } from './ui'

const CHIPS = { new: ['new', 'New'], changed: ['changed', 'Changed'], same: ['', 'Same'], gone: ['', 'Not in the list'] } as const
const ORDER = { new: 0, changed: 1, gone: 2, same: 3 }
const FEW = 100

/** One table with a row for each event makes the containers of Dem and FiM. */
export function ArxmlFaults({ hub }: { hub: Hub }) {
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [done, setDone] = useState(0)
  const [most, setMost] = useState(FEW)
  const about = useQuery({
    queryKey: [...hub.key, 'faults', hub.data.print],
    queryFn: () => call<{ events: number; dtcs: number; functions: number; inhibitions: number }>(`${arxmlPath(hub.project.id)}/faults${search({ scope: hub.scope })}`),
  })
  const run = useMutation({
    mutationFn: ({ file, print }: { file: File; print?: string }) => give<FaultPlan>(hub.project.id, 'faults', file, { scope: hub.scope, ...(print ? { apply: true, print } : {}) }),
    onSuccess: async (plan) => { if (plan.done) { setDone(plan.total); await hub.changed() } },
  })
  const look = (file: File) => { setDone(0); setMost(FEW); setFile(file); run.mutate({ file }) }
  const plan = run.data
  const count = (state: string) => plan?.rows.filter((r) => r.state === state).length ?? 0
  const there = about.data
  return (
    <div className="page">
      <h1>Fault list for Dem and FiM</h1>
      <p className="muted">One table with a row for each event: its DTC, the code, the functions that it blocks, and its parameters. From it come the events and DTCs in Dem, and the functions and inhibitions in FiM. A new one is made like one that is there, and gets the next free ID.</p>
      <ErrorText error={about.error} />
      {there && !there.events ? <p>There are no events of Dem in these files. At least one is needed, with its DTC, so that new ones can be made like it.</p> : there && (
        <>
          <p>{plural(there.events, 'event')}, {plural(there.dtcs, 'DTC')}, {plural(there.functions, 'function')} and {plural(there.inhibitions, 'inhibition')} are here.</p>
          <div className="buttons">
            <a className="button" download href={arxmlAddress(hub.project.id, 'faults/sheet', { scope: hub.scope })}>Download the list as Excel</a>
            <button className="primary" onClick={() => input.current?.click()}>{file ? 'Load another list' : 'Load a list'}</button>
            {file && <span className="wrap">{file.name}</span>}
            <input ref={input} type="file" hidden aria-label="Fault list" accept=".xlsx,.xlsm,.csv" onChange={(e) => { const next = e.target.files?.[0]; e.target.value = ''; if (next) look(next) }} />
          </div>
        </>
      )}
      {!file && !!there?.events && (
        <dl className="faults-help">
          <div><dt>Event</dt><dd>Its name. Only this column is needed, and an event that is not in the list stays as it is.</dd></div>
          <div><dt>DTC, DTC code</dt><dd>Such as <code>0xC10011</code> or <code>U0100-11</code>. A list with only the code is fine too. If both are empty, the event has no DTC.</dd></div>
          <div><dt>Functions</dt><dd>What it blocks, one in each line or with commas between them. With a mask, it is <code>Name: FIM_TESTED</code>. If it is empty, the event blocks nothing.</dd></div>
          <div><dt>Like</dt><dd>Another event, if a new one should be made like this one. Else it is the one that fits best.</dd></div>
          <div><dt>All others</dt><dd>Parameters by their names, such as <code>DemOperationCycleRef</code>. An empty cell leaves it as it is.</dd></div>
        </dl>
      )}
      {run.isPending && <Loading small text="Comparing the list with the configuration" />}
      <ErrorText error={run.error} />
      {done > 0 && <p><strong className="good">✓ {plural(done, 'change')} taken over.</strong> <a href={hub.link('changes')}>Look at them, and save them to your PC</a></p>}
      {plan && !run.isPending && !plan.done && (
        <>
          {plan.errors.length > 0 && <div className="access-requests"><p><strong>Nothing can be taken over until this is right:</strong></p><ul>{plan.errors.map((e) => <li key={e}>{e}</li>)}</ul></div>}
          {plan.notes.map((note) => <p key={note} className="warned small wrap">{note}</p>)}
          {!plan.errors.length && <>
            <h2>Events</h2>
            <p className="muted">{count('new')} new, {count('changed')} changed, {count('same')} the same{count('gone') > 0 && `, ${count('gone')} not in the list`}</p>
            <table className="plain">
              <thead><tr><th>Event</th><th>What happens</th></tr></thead>
              <tbody>{[...plan.rows].sort((a, b) => ORDER[a.state] - ORDER[b.state]).slice(0, most).map((r) => (
                <tr key={r.name}><td className="wrap">{r.name}</td><td><span className={`chip ${CHIPS[r.state][0]}`}>{CHIPS[r.state][1]}</span> <span className="muted">{r.why}</span></td></tr>
              ))}</tbody>
            </table>
            {plan.rows.length > most && <button onClick={() => setMost(plan.rows.length)}>Show {plan.rows.length - most} more</button>}
            <div className="buttons"><button className="primary" disabled={!plan.total} onClick={() => run.mutate({ file: file!, print: plan.print })}>{plan.total ? `Take over ${plural(plan.total, 'change')}` : 'Nothing to take over'}</button></div>
            {plan.total > 0 && <><h2>Changes in the containers</h2><ChangeList changes={plan.changes} total={plan.total} hub={hub} /></>}
          </>}
        </>
      )}
    </div>
  )
}
