import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Fragment, useState } from 'react'
import { type Change, type Changed, call, type Difference, type Kind, type Page, type Project, reportAddress, search, type Variant } from './api'
import { ChooseOther, familyOf, inOrder, isBefore, useOther } from './Other'
import { Files, useFiles } from './Files'
import { useReviewed } from './reviewed'
import { go, href, type Route, tableHref } from './route'
import { labelIn } from './topics'
import { Arrow, Breakable, ErrorText, number, plural, SearchField, STATES } from './ui'

const STEP = 100
const FEW = 6

/** This variant against another one, of this upload or of another one. */
export function Compare({ project, variant, route }: { project: Project; variant: Variant; route: Route }) {
  const other = useOther(route, project, variant, false)
  // From an earlier version to a later one, also when somebody looks at the later one
  const older = isBefore(other.project, project)
  const [from, till] = inOrder(older, { project, variant }, { project: other.project, variant: other.variant })
  const query = { a: from.variant?.id, b: till.variant?.id, other: till.project?.id }
  const choice = { in: other.project?.id, with: other.variant?.id }
  const sides: Sides = {
    project: from.project?.id ?? '', query, key: [from.project?.id, from.variant?.id, till.project?.id, till.variant?.id].join(' '),
    route: { ...route, project: from.project?.id, variant: from.variant?.id },
    other: { ...route, project: till.project?.id, variant: till.variant?.id },
    names: other.project?.id === project.id ? [variant.name, other.variant?.name ?? ''] : [`${from.project?.name}, ${from.variant?.name}`, `${till.project?.name}, ${till.variant?.name}`],
    page: (values) => href(project.id, variant.id, 'compare', { ...choice, ...values }),
    pair: (id, a, b) => { const [row, to] = inOrder(older, a, b); return href(project.id, variant.id, 'pair', { id, row, ...choice, to }) },
  }
  const result = useQuery({
    queryKey: ['compare', sides.project, query],
    queryFn: () => call<Difference>(`/projects/${sides.project}/compare${search(query)}`),
    enabled: !!other.variant,
    staleTime: Infinity,
  })
  const files = useFiles(sides)
  if (!other.loaded) return <ErrorText error={other.error} />
  if (!other.variant) return <div className="page"><h1>Changes</h1><p className="muted">This needs a second variant that was read. Upload other files on the first page, or choose another variant of this upload at the top.</p></div>
  const tab = route.query.get('tab') ?? 'objects'
  const sameFamily = other.project!.id !== project.id && familyOf(other.project!) === familyOf(project)
  const own = <strong className="wrap">{project.name}, {variant.name}</strong>
  const choose = <ChooseOther other={other} own={project} onChange={(p, v) => go(href(project.id, variant.id, 'compare', { in: p, with: v, tab, id: route.query.get('id') ?? undefined }), true)} />
  const sum = (count: (k: Kind) => number) => result.data?.objects.reduce((all, k) => all + count(k), 0)
  const tabs: [string, string, number | undefined][] = [
    ['objects', 'Objects', sum(differing)],
    ['files', 'Source code', files.data?.files.filter((f) => !f.report && (f.state !== 'changed' || f.code.added + f.code.removed > 0)).length],
    ['settings', 'Settings', result.data?.macros_total],
    ['tables', 'Table sizes', result.data?.tables.filter((t) => t.a !== t.b).length],
  ]
  return (
    <div className="page wide">
      <div className="tools">
        <h1>Changes</h1>
        <span className="spacer" />
        <span className="muted">Report</span>
        <a className="button" download title="Every difference in a line of its own, with room for the result of the review" href={reportAddress(sides.project, query, 'xlsx')}>Excel</a>
        <a className="button" download title="To read and print, or to import into Confluence" href={reportAddress(sides.project, query, 'docx')}>Word</a>
        {!sameFamily && <a className="button" href={href(other.project!.id, other.variant.id, 'compare', { in: project.id, with: variant.id, tab })}>Swap</a>}
      </div>
      <div className="from-to">
        <div><span className="muted">From</span>{older ? choose : own}</div>
        <span className="muted"><Arrow /></span>
        <div><span className="muted">To</span>{older ? own : choose}</div>
      </div>
      <nav className="tabs" aria-label="Kinds of changes">
        {tabs.map(([name, title, count]) => <a key={name} href={sides.page({ tab: name })} aria-current={tab === name ? 'page' : undefined}>{title} {count !== undefined && <span className="badge">{number(count)}</span>}</a>)}
      </nav>
      <ErrorText error={result.error} />
      {tab === 'files' ? <Files key={sides.key} sides={sides} /> : result.isPending ? <p className="muted">Comparing…</p> : result.data && (
        tab === 'settings' ? <Settings data={result.data} names={sides.names} />
          : tab === 'tables' ? <Tables data={result.data} names={sides.names} />
          : <Objects kinds={result.data.objects} sides={sides} />)}
    </div>
  )
}

const differing = (k: Kind) => (Object.keys(STATES) as Change[]).reduce((all, state) => all + k[state], 0)
const has = (text: string, words: string) => words.toLowerCase().split(/\s+/).every((word) => text.toLowerCase().includes(word))

function Settings({ data, names }: { data: Difference; names: [string, string] }) {
  const [words, setWords] = useState('')
  const macros = data.macros.filter((m) => has(`${m.module} ${m.name}`, words))
  const none = <span className="muted">not there</span>
  if (!data.macros.length) return <p className="empty">All settings are the same.</p>
  return (
    <>
      <div className="tools"><SearchField value={words} onChange={setWords} label="Filter by name" /><span className="muted">{plural(macros.length, 'define')} with another value</span></div>
      <table className="plain"><thead><tr><th>Module</th><th>Name</th>{names.map((n) => <th key={n}>{n}</th>)}</tr></thead>
        <tbody>{macros.slice(0, 500).map((m) => (
          <tr key={`${m.module}.${m.name}`}><td>{m.module}</td><td className="mono">{m.name}</td><td className="mono">{m.a ?? none}</td><td className="mono">{m.b ?? none}</td></tr>
        ))}</tbody></table>
      {macros.length > 500 && <p className="muted">These are the first 500 of {number(data.macros_total)}. Filter by name to see others.</p>}
    </>
  )
}

function Tables({ data, names }: { data: Difference; names: [string, string] }) {
  const [words, setWords] = useState('')
  const [all, setAll] = useState(false)
  const tables = data.tables.filter((t) => (all || t.a !== t.b) && has(t.id, words))
  const size = (value: number | null) => (value === null ? <span className="muted">not there</span> : number(value))
  return (
    <>
      <div className="tools">
        <SearchField value={words} onChange={setWords} label="Filter by name" />
        <label className="check"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />Show tables with the same size too</label>
      </div>
      {tables.length ? (
        <table className="plain"><thead><tr><th>Table</th>{names.map((n) => <th key={n} className="right">Rows in {n}</th>)}</tr></thead>
          <tbody>{tables.map((t) => <tr key={t.id}><td>{t.id}</td><td className="right">{size(t.a)}</td><td className="right">{size(t.b)}</td></tr>)}</tbody></table>
      ) : <p className="empty">No table has another number of rows.</p>}
    </>
  )
}

/** Both variants, and how the page calls them. The key is for what was reviewed of this pair. */
export interface Sides { project: string; query: Record<string, string | undefined>; route: Route; other: Route; key: string; names: [string, string]
  /** Addresses of this comparison, and of two of its objects: the one before and the one after */
  page: (values: Record<string, string | undefined>) => string; pair: (id: string, a: number, b: number) => string }

function Objects({ kinds, sides }: { kinds: Kind[]; sides: Sides }) {
  const { route } = sides
  const differs = (k: Kind) => differing(k) > 0
  const asked = kinds.find((k) => k.id === route.query.get('id'))
  const chosen = asked ?? kinds.find((k) => k.id === 'Overview.Events' && differs(k)) ?? kinds.find(differs)
  const state = asked ? route.query.get('state') ?? '' : ''
  const to = (id: string, only?: string) => sides.page({ id, state: only })
  return (
    <>
      <p className="muted">Found again by their name. A number that only moved, because another object came before it, is no change. One with another name counts as renamed if it kept its DTC code, its CAN ID or its persistent ID, or if its name and its values are close.</p>
      <table className="plain counts">
        <thead><tr><th>Kind</th>{Object.values(STATES).map((text) => <th key={text} className="right">{text}</th>)}<th className="right">Same</th></tr></thead>
        <tbody>{kinds.map((k) => (
          <tr key={k.id} className={k.id === chosen?.id ? 'current' : undefined}>
            <td>{differs(k) ? <a href={to(k.id)} aria-current={k.id === chosen?.id || undefined}>{k.title}</a> : k.title}</td>
            {(Object.keys(STATES) as Change[]).map((s) => <td key={s} className="right">{k[s] ? <a href={to(k.id, s)}>{number(k[s])}</a> : <span className="muted">0</span>}</td>)}
            <td className="right muted">{number(k.same)}</td>
          </tr>
        ))}</tbody>
      </table>
      {chosen && <Changes key={`${chosen.id} ${state}`} kind={chosen} state={state} sides={sides} />}
    </>
  )
}

function Changes({ kind, state, sides }: { kind: Kind; state: string; sides: Sides }) {
  const [q, setQ] = useState('')
  const [limit, setLimit] = useState(STEP)
  const found = useQuery({
    queryKey: ['compare', sides.project, sides.query, kind.id, state, q, limit],
    queryFn: () => call<Page<Changed>>(`/projects/${sides.project}/compare/objects${search({ ...sides.query, id: kind.id, state, q, limit })}`),
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  })
  const { done, toggle } = useReviewed(sides.key)
  const rows = found.data?.rows ?? []
  const only = (side: 'a' | 'b') => kind.missing.filter((m) => m.only === side).map((m) => m.symbol).join(', ')
  return (
    <section className="changes" aria-label={kind.title}>
      <div className="tools">
        <h3>{kind.title}{state && `: ${STATES[state as Change]?.toLowerCase()}`}</h3>
        <SearchField value={q} onChange={(text) => { setQ(text); setLimit(STEP) }} label="Filter by name or value" />
        <span className="muted">{found.data && plural(found.data.total, 'object')}{rows.some((r) => done.has(mark(kind.id, r))) && `, ${number(rows.filter((r) => done.has(mark(kind.id, r))).length)} reviewed`}</span>
      </div>
      {only('a') && <p className="warned small">Not compared, because only the first one has it: {only('a')}.</p>}
      {only('b') && <p className="warned small">Not compared, because only the second one has it: {only('b')}.</p>}
      <ErrorText error={found.error} />
      {found.data?.total === 0 && <p className="empty">Nothing that differs has this.</p>}
      {rows.length > 0 && (
        <table className="plain">
          <thead><tr><th className="tick" title="Reviewed (only in this browser)">✓</th><th>Name</th><th>State</th><th>Differences</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={`${r.a} ${r.b}`} className={done.has(mark(kind.id, r)) ? 'done' : undefined}>
              <td className="tick"><input type="checkbox" checked={done.has(mark(kind.id, r))} onChange={() => toggle(mark(kind.id, r))} aria-label={`${r.name} is reviewed`} /></td>
              <td><a href={r.a !== null && r.b !== null ? sides.pair(kind.id, r.a, r.b) : r.a !== null ? tableHref(sides.route, kind.id, r.a) : tableHref(sides.other, kind.id, r.b!)}><Breakable text={r.name} />{r.to && <> <Arrow /> <Breakable text={r.to} /></>}</a>{r.why && <div className="muted small">{r.why}</div>}</td>
              <td><span className={`chip ${r.state}`}>{STATES[r.state]}</span></td>
              <td><Values id={kind.id} row={r} /></td>
            </tr>
          ))}</tbody>
        </table>
      )}
      {found.data && rows.length < found.data.total && (limit < 1000
        ? <p><button onClick={() => setLimit((now) => Math.min(1000, now + STEP * 3))}>Show more</button> <span className="muted">{number(rows.length)} of {number(found.data.total)}</span></p>
        : <p className="muted">These are the first {number(rows.length)} of {number(found.data.total)}. Filter by name to see others.</p>)}
    </section>
  )
}

const mark = (id: string, r: Changed) => `${id} ${r.a} ${r.b} ${r.print}`

/** Several files can say the same thing about an object. Here, the first one is enough. */
function Values({ id, row }: { id: string; row: Changed }) {
  const changes = new Map<string, Changed['changes'][number]>()
  for (const change of row.changes) {
    // The array with the codes says the same once more
    const isCode = /^Dem_Cfg_CalibDtc_/.test(change.symbol) && changes.has('DTC code')
    const label = isCode ? 'DTC code' : labelIn(id, change.symbol, change.name)
    if (!changes.has(label)) changes.set(label, change)
  }
  const none = <span className="muted">nothing</span>
  const some = [...changes].slice(0, FEW)
  return (
    <dl className="values">
      {some.map(([label, { a, b }]) => (
        <Fragment key={label}><dt>{label}</dt><dd>{a === null ? none : <Breakable text={a} />} <Arrow label="is now" /> <strong>{b === null ? none : <Breakable text={b} />}</strong></dd></Fragment>
      ))}
      {changes.size > FEW && <dd className="muted more">and {changes.size - FEW} more</dd>}
    </dl>
  )
}
