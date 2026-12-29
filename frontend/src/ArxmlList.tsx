import { useMutation, useQuery } from '@tanstack/react-query'
import { Fragment, type ReactNode, useRef, useState } from 'react'
import { call, search } from './api'
import type { Hub } from './Arxml'
import { arxmlAddress, arxmlPath, give, type ListName, type ListPlan, releaseNote } from './arxml'
import { ChangeList } from './ArxmlChanges'
import { Loading } from './Muncher'
import { ErrorText, plural } from './ui'

const CHIPS = { new: ['new', 'New'], changed: ['changed', 'Changed'], same: ['', 'Same'], gone: ['', 'Not in the list'] } as const
const ORDER = { new: 0, changed: 1, gone: 2, same: 3 }
const FEW = 100

/** `is_name`: the column has the name of the container. `many`: more of them are in more rows. */
interface Attribute { name: string; container: string; of: string; used: number; all: number; choices: string[]; release: string; is_name?: boolean; many?: boolean }
interface About {
  attributes: Attribute[]
  events?: number; dtcs?: number; functions?: number; inhibitions?: number; missing?: string[] // of faults
  possible?: boolean; count?: number; apart?: string[]; fixed?: string[] // of the others
}
interface Text { title: string; one: string; column: string; intro: string; help: [string, ReactNode][]; none: string }

const EMPTY: [string, ReactNode] = ['All others', 'Attributes by their names. An empty cell leaves it as it is, and nothing is ever deleted.']
const SHARED = 'If only some of those that share one get other values, they get a container of their own, and the others stay as they are.'
const LIKE: [string, ReactNode] = ['Like', 'Another one, if a new one should be made like this one. Else it is the one that fits best.']

export const LISTS: Record<ListName, Text> = {
  faults: {
    title: 'Fault list for Dem and FiM', one: 'event', column: 'Event',
    intro: 'One table with a row for each event: its DTC, the code, the functions that it blocks, and its parameters. From it come the events and DTCs in Dem, and the functions and inhibitions in FiM. A new one is made like one that is there, and gets the next free ID.',
    none: 'There are no events of Dem in these files. At least one is needed, with its DTC, so that new ones can be made like it.',
    help: [
      ['Event', 'Its name. Only this column is needed, and an event that is not in the list stays as it is.'],
      ['DTC, DTC code', <>Such as <code>0xC10011</code> or <code>U0100-11</code>. A list with only the code is fine too. If both are empty, the event has no DTC.</>],
      ['Functions', <>What it blocks, one in each line or with commas between them. With a mask, it is <code>Name: FIM_TESTED</code>. If it is empty, the event blocks nothing.</>],
      ['Like', 'Another event, if a new one should be made like this one. Else it is the one that fits best.'],
      ['All others', <>Parameters by their names, such as <code>DemOperationCycleRef</code>. An empty cell leaves it as it is.</>],
    ],
  },
  blocks: {
    title: 'List of NvM blocks', one: 'block', column: 'Name',
    intro: 'One table with a row for each NVRAM block: its size, how it is stored, its block in Fee or Ea, and all its other attributes. A new one is made like one that is there, and gets the next free ID.',
    none: 'There is no NvM in these files.',
    help: [
      ['Name', 'Of the block. Only this column is needed, and a block that is not in the list stays as it is.'],
      ['NvMNvramBlockIdentifier', 'The ID. A new block without one gets the next free one.'],
      ['NvMNameOfFeeBlock', <>Its block in Fee, or <code>NvMNameOfEaBlock</code> for one in Ea. That one has to be made in Fee or Ea too. It is never copied from another block, and neither are the addresses and the functions.</>],
      LIKE, EMPTY,
    ],
  },
  dids: {
    title: 'List of DIDs', one: 'DID', column: 'Name',
    intro: 'One table for all DIDs of Dcm: the identifier, the signals with their data, and who can read, write and control it. From it come DcmDspDid, DcmDspDidSignal, DcmDspData and DcmDspDidInfo.',
    none: 'There is no Dcm in these files.',
    help: [
      ['Name', 'Of the container. Only this column is needed. A DID with several signals has a row for each, all with the same name.'],
      ['DcmDspDidIdentifier', <>Such as <code>0xF190</code>. A new DID needs it.</>],
      ['DcmDspDidSignal', 'The name of the signal. With a new name, it is one more signal, and it gets its own DcmDspData.'],
      ['DcmDspDidInfoRef', <>Several DIDs can have the same one, with its sessions and security levels. {SHARED}</>],
      LIKE, EMPTY,
    ],
  },
  routines: {
    title: 'List of routines', one: 'routine', column: 'Name',
    intro: 'One table for all routines of Dcm: the identifier, how it is started, stopped and asked for its result, with the signals of each, and who can do that.',
    none: 'There is no Dcm in these files.',
    help: [
      ['Name', 'Of the container. Only this column is needed. A routine with several signals has more rows with the same name.'],
      ['DcmDspRoutineIdentifier', <>Such as <code>0x0203</code>. A new routine needs it.</>],
      ['…Signal', <>The name of a signal, such as <code>DcmDspStartRoutineInSignal</code>. With a new name, it is one more signal.</>],
      ['…CommonAuthorizationRef', <>Several routines can have the same one. {SHARED}</>],
      LIKE, EMPTY,
    ],
  },
}

/** One table with a row for each event, block, DID or routine makes all its containers. */
export function ArxmlList({ hub, list }: { hub: Hub; list: ListName }) {
  const text = LISTS[list]
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [done, setDone] = useState(0)
  const [most, setMost] = useState(FEW)
  const [all, setAll] = useState(false)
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
  const ready = !!(there?.events || there?.possible)
  return (
    <div className="page">
      <h1>{text.title}</h1>
      <p className="muted">{text.intro}</p>
      <ErrorText error={about.error} />
      {there && !ready ? <p>{text.none}</p> : there && (
        <>
          <p>{list === 'faults'
            ? <>{plural(there.events!, 'event')}, {plural(there.dtcs!, 'DTC')}, {plural(there.functions!, 'function')} and {plural(there.inhibitions!, 'inhibition')} are here.</>
            : there.count ? <>{plural(there.count, text.one)} {there.count === 1 ? 'is' : 'are'} here.</> : `There is no ${text.one} yet. The first one is made as AUTOSAR says, so look at all of its values.`}</p>
          <div className="buttons">
            <a className="button" download href={arxmlAddress(hub.project.id, `lists/${list}/sheet`, { scope: hub.scope, all: all ? 'true' : undefined })}>Download the list as Excel</a>
            <button className="primary" onClick={() => input.current?.click()}>{file ? 'Load another list' : 'Load a list'}</button>
            <label className="check"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Also attributes that are not used yet</label>
            {file && <span className="wrap">{file.name}</span>}
            <input ref={input} type="file" hidden aria-label="List" accept=".xlsx,.xlsm,.csv" onChange={(e) => { const next = e.target.files?.[0]; e.target.value = ''; if (next) look(next) }} />
          </div>
        </>
      )}
      {!file && ready && <dl className="faults-help">{text.help.map(([name, about]) => <div key={name}><dt>{name}</dt><dd>{about}</dd></div>)}</dl>}
      {!file && ready && <Attributes about={there!} faults={list === 'faults'} one={text.one} />}
      {run.isPending && <Loading small text="Comparing the list with the configuration" />}
      <ErrorText error={run.error} />
      {done > 0 && <p><strong className="good">✓ {plural(done, 'change')} taken over.</strong> <a href={hub.link('changes')}>Look at them, and save them to your PC</a></p>}
      {plan && !run.isPending && !plan.done && (
        <>
          {plan.errors.length > 0 && <div className="access-requests"><p><strong>Nothing can be taken over until this is right:</strong></p><ul>{plan.errors.map((e) => <li key={e}>{e}</li>)}</ul></div>}
          {plan.notes.map((note) => <p key={note} className="warned small wrap">{note}</p>)}
          {!plan.errors.length && <>
            <h2>{list === 'faults' ? 'Events' : text.title.replace('List of ', '').replace(/^r/, 'R')}</h2>
            <p className="muted">{count('new')} new, {count('changed')} changed, {count('same')} the same{count('gone') > 0 && `, ${count('gone')} not in the list`}</p>
            <table className="plain">
              <thead><tr><th>{text.column}</th><th>What happens</th></tr></thead>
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

/** What the list can have, so that nobody has to guess the names. */
function Attributes({ about, faults, one }: { about: About; faults: boolean; one: string }) {
  const groups = new Map<string, Attribute[]>()
  for (const a of about.attributes) {
    const title = !faults ? (a.of === a.container ? a.of : `${a.of}: ${a.container}`) : `${a.of === 'event' ? 'Event' : 'DTC'}: ${a.container}`
    groups.set(title, [...(groups.get(title) ?? []), a])
  }
  return (
    <details>
      <summary>All {about.attributes.length} {faults ? 'attributes of an event and its DTC' : `columns that a ${one} can have`}</summary>
      <p className="muted">Each name is a column that the list can have. They are those of your files, and all others that AUTOSAR has. One that nothing uses yet is written as AUTOSAR says, so look if your build tool knows it.</p>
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
