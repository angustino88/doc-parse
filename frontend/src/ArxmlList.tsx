import { useMutation, useQuery } from '@tanstack/react-query'
import { Fragment, useRef, useState } from 'react'
import { call, search } from './api'
import type { Hub } from './Arxml'
import { arxmlAddress, arxmlPath, give, type ListKind, type ListName, type ListPlan, releaseNote } from './arxml'
import { ChangeList } from './ArxmlChanges'
import { Loading } from './Muncher'
import { ErrorText, plural } from './ui'

const CHIPS = { new: ['new', 'New'], changed: ['changed', 'Changed'], same: ['', 'Same'], gone: ['', 'Not in the list'] } as const
const ORDER = { new: 0, changed: 1, gone: 2, same: 3 }
const FEW = 100

/** `is_name`: the column has the name of the container. `many`: more of them are in more rows. */
interface Attribute { name: string; container: string; of: string; used: number; all: number; choices: string[]; release: string; is_name?: boolean; many?: boolean }
interface Column { title: string; group: string; hint: string; need: boolean; example: string; autosar: string; more: boolean; used: boolean }
interface About {
  lists?: { list: ListKind; count: number }[] // of the file with all of them, and nothing else
  attributes?: Attribute[]; columns?: Column[]
  events?: number; dtcs?: number; functions?: number; inhibitions?: number; missing?: string[] // of faults
  possible?: boolean; count?: number; apart?: string[]; fixed?: string[] // of the others
}
interface Text { title: string; one: string; column: string; intro: string; more: string; none: string }

const SHARED = 'If only some of those that share one get other values, they get a container of their own, and the others stay as they are.'

export const LISTS: Record<ListName, Text> = {
  project: {
    title: 'All in one Excel file', one: 'one', column: 'Name',
    intro: 'One Excel file for the project, with a sheet for events and DTCs, DIDs, routines and NvM blocks. It has what is in the configuration now, and empty rows for new ones. Its first sheet says how to fill it in.',
    more: 'An event with no DTC code and no DTC name has no DTC, and one with no Function IDs (FID) has no inhibition.', none: 'There is no Dem, Dcm or NvM in these files.',
  },
  faults: {
    title: 'Events and DTCs for Dem and FiM', one: 'event', column: 'Event',
    intro: 'One table with a row for each DemEventParameter: its DTC, event processing, debouncing, confirmation and aging, indicator, freeze frame and extended data, and the FIDs that it inhibits. From it come DemEventParameter, DemDTC and DemDTCAttributes in Dem, and FiMFID and FiMInhibitionConfiguration in FiM.',
    more: 'If DTC code and DTC name are both empty, the event has no DTC. If Function IDs (FID) is empty, it has no inhibition. A FID that is not there yet is a new FiMFID.',
    none: 'There are no events of Dem in these files. At least one is needed, with its DTC, so that new ones can be made like it.',
  },
  dids: {
    title: 'List of DIDs', one: 'DID', column: 'DID',
    intro: 'One table with a row for each signal of a DID: its byte position, length and data type, its read and write functions, and the sessions and security levels. From it come DcmDspDid, DcmDspDidSignal, DcmDspData and DcmDspDidInfo.',
    more: `Several DIDs can share a DcmDspDidInfo with its sessions and security levels. ${SHARED}`,
    none: 'There is no Dcm in these files.',
  },
  routines: {
    title: 'List of routines', one: 'routine', column: 'Routine',
    intro: 'One table with a row for each in and out signal of a routine: its start, stop and request results functions, and the sessions and security levels.',
    more: `Several routines can share an authorization. ${SHARED}`,
    none: 'There is no Dcm in these files.',
  },
  blocks: {
    title: 'List of NvM blocks', one: 'block', column: 'Block',
    intro: 'One table with a row for each NvMBlockDescriptor: block length, management type, CRC, ReadAll and WriteAll, and its block in Fee or Ea.',
    more: 'A new block gets the next free ID. Its block in Fee or Ea has to be made there too.',
    none: 'There is no NvM in these files.',
  },
}

/** One table with a row for each event, block, DID or routine makes all its containers. */
export function ArxmlList({ hub, list }: { hub: Hub; list: ListName }) {
  const text = LISTS[list]
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [done, setDone] = useState(0)
  const [most, setMost] = useState(FEW)
  const about = useQuery({
    queryKey: [...hub.key, 'list', list, hub.data.print],
    queryFn: () => call<About>(`${arxmlPath(hub.project.id)}/lists/${list}${search({ scope: hub.scope })}`),
  })
  const run = useMutation({
    mutationFn: ({ file, print }: { file: File; print?: string }) => give<ListPlan>(hub.project.id, `lists/${list}`, file, { scope: hub.scope, ...(print ? { apply: true, print } : {}) }),
    onSuccess: async (plan) => { if (plan.done) { setDone(plan.total); await hub.changed() } },
  })
  const look = (file: File) => { setDone(0); setMost(FEW); setFile(file); run.mutate({ file }) }
  const plan = run.data
  const count = (state: string) => plan?.rows.filter((r) => r.state === state).length ?? 0
  const there = about.data
  const ready = !!(there?.events || there?.possible || there?.lists?.length)
  return (
    <div className="page">
      <h1>{text.title}</h1>
      <p className="muted">{text.intro}</p>
      <ErrorText error={about.error} />
      {there && !ready ? <p>{text.none}</p> : there && (
        <>
          <p>{there.lists ? <>{there.lists.map((l, i) => <Fragment key={l.list}>{i > 0 && ', '}<a href={hub.link(l.list)}>{plural(l.count, LISTS[l.list].one)}</a></Fragment>)} are here.</>
            : list === 'faults'
            ? <>{plural(there.events!, 'event')}, {plural(there.dtcs!, 'DTC')}, {plural(there.functions!, 'function')} and {plural(there.inhibitions!, 'inhibition')} are here.</>
            : there.count ? <>{plural(there.count, text.one)} {there.count === 1 ? 'is' : 'are'} here.</> : `There is no ${text.one} yet. The first one is made as AUTOSAR says, so look at all of its values.`}</p>
          <div className="buttons">
            <a className="button" download href={arxmlAddress(hub.project.id, `lists/${list}/form`, { scope: hub.scope })}>Download the Excel file to fill in</a>
            <button className="primary" onClick={() => input.current?.click()}>{file ? 'Load another one' : 'Load the filled in file'}</button>
            {file && <span className="wrap">{file.name}</span>}
            <input ref={input} type="file" hidden aria-label="List" accept=".xlsx,.xlsm,.csv" onChange={(e) => { const next = e.target.files?.[0]; e.target.value = ''; if (next) look(next) }} />
          </div>
        </>
      )}
      {!file && ready && <Rules more={text.more} />}
      {!file && ready && there?.columns && <>
        <Columns title="The columns of the Excel file" open columns={there.columns.filter((c) => !c.more)} />
        <Columns title={`${plural(there.columns.filter((c) => c.more).length, 'more column')}, folded in the Excel file. Click the + above “Same as”`} columns={there.columns.filter((c) => c.more)} />
      </>}
      {!file && ready && list !== 'project' && <Attributes hub={hub} list={list} about={there!} one={text.one} />}
      {run.isPending && <Loading small text="Comparing the list with the configuration" />}
      <ErrorText error={run.error} />
      {done > 0 && <p><strong className="good">✓ {plural(done, 'change')} taken over.</strong> <a href={hub.link('changes')}>Look at them, and save them to your PC</a></p>}
      {plan && !run.isPending && !plan.done && (
        <>
          {plan.errors.length > 0 && <div className="access-requests"><p><strong>Nothing can be taken over until this is right:</strong></p><ul>{plan.errors.map((e) => <li key={e}>{e}</li>)}</ul></div>}
          {plan.notes.map((note) => <p key={note} className="warned small wrap">{note}</p>)}
          {!plan.errors.length && <>
            <h2>What is in the file</h2>
            <p className="muted">{count('new')} new, {count('changed')} changed, {count('same')} the same{count('gone') > 0 && `, ${count('gone')} not in the list`}</p>
            <table className="plain">
              <thead><tr>{list === 'project' && <th>Kind</th>}<th>{text.column}</th><th>What happens</th></tr></thead>
              <tbody>{[...plan.rows].sort((a, b) => ORDER[a.state] - ORDER[b.state]).slice(0, most).map((r) => (
                <tr key={`${r.list} ${r.name}`}>{list === 'project' && <td>{LISTS[r.list].column}</td>}<td className="wrap">{r.name}</td><td><span className={`chip ${CHIPS[r.state][0]}`}>{CHIPS[r.state][1]}</span> <span className="muted">{r.why}</span></td></tr>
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

function Rules({ more }: { more: string }) {
  return (
    <ul className="muted">
      <li>An empty cell changes nothing. For a new one, the value comes from the most similar one that is there, or from the one in <strong>Same as</strong>.</li>
      <li>Nothing is ever deleted because its row is not there.</li>
      {more && <li>{more}</li>}
      <li>Your own Excel or CSV list works too, if it has the same titles. Other rows can be above them, and other columns are left out.</li>
    </ul>
  )
}

/** What to write in the Excel file. */
function Columns({ title, open, columns }: { title: string; open?: boolean; columns: Column[] }) {
  return (
    <details open={open}>
      <summary>{title}</summary>
      <table className="plain">
        <thead><tr><th>Column</th><th>What to write</th><th>Example</th><th>Name in AUTOSAR</th></tr></thead>
        <tbody>{columns.map((c, i) => (
          <Fragment key={c.title}>
            {c.group !== columns[i - 1]?.group && <tr><th colSpan={4} scope="rowgroup">{c.group}</th></tr>}
            <tr><td>{c.title}{c.need && <> <span className="chip">Needed</span></>}</td><td className="muted">{c.hint}</td><td className="wrap">{c.example}</td><td className="wrap small muted">{c.autosar}{!c.used && ' (not used yet)'}</td></tr>
          </Fragment>
        ))}</tbody>
      </table>
    </details>
  )
}

/** For what the Excel file does not have: a list with the names of AUTOSAR. */
function Attributes({ hub, list, about, one }: { hub: Hub; list: ListKind; about: About; one: string }) {
  const [all, setAll] = useState(false)
  const faults = list === 'faults', attributes = about.attributes ?? []
  const groups = new Map<string, Attribute[]>()
  for (const a of attributes) {
    const title = !faults ? (a.of === a.container ? a.of : `${a.of}: ${a.container}`) : `${a.of === 'event' ? 'Event' : 'DTC'}: ${a.container}`
    groups.set(title, [...(groups.get(title) ?? []), a])
  }
  return (
    <details>
      <summary>For experts: all {attributes.length} attributes of {faults ? 'an event and its DTC' : `a ${one}`}</summary>
      <p className="muted">Each name can be one more column of your file. They are those of your files, and all others that AUTOSAR has. One that nothing uses yet is written as AUTOSAR says, so look if your build tool knows it.</p>
      <div className="buttons">
        <a className="button" download href={arxmlAddress(hub.project.id, `lists/${list}/sheet`, { scope: hub.scope, all: all ? 'true' : undefined })}>Download a list with these names</a>
        <label className="check"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Also attributes that are not used yet</label>
      </div>
      <table className="plain">
        <thead><tr><th>Column</th><th>Used by</th><th>Values</th></tr></thead>
        <tbody>{[...groups].map(([title, attributes]) => (
          <Fragment key={title}>
            <tr><th colSpan={3} scope="rowgroup">{title}{attributes.some((a) => a.many) && <span className="muted"> (several, one in each row)</span>}</th></tr>
            {attributes.map((a) => (
              <tr key={a.name}>
                <td className="wrap">{a.name}{a.release && !a.used && <span className="muted"> ({releaseNote(a.release)})</span>}</td>
                <td>{a.used ? `${a.used} of ${a.all}` : <span className="muted">Not yet</span>}</td>
                <td className="wrap small">{a.is_name ? <span className="muted">The name of this container. With one, it is there</span> : a.choices.join(', ')}</td>
              </tr>
            ))}
          </Fragment>
        ))}</tbody>
      </table>
      {!!about.missing?.length && <p className="muted">Not possible here, because these files have none that a new one could be made like: {about.missing.join(', ')}.</p>}
      {!!about.apart?.length && <p className="muted">Only in their own tables, because a signal can have several of them: {about.apart.join(', ')}.</p>}
      {!!about.fixed?.length && <p className="muted">Only in your AUTOSAR editor, because their values have several parts: {about.fixed.join(', ')}.</p>}
    </details>
  )
}
