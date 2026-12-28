import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Fragment, useState } from 'react'
import { type Change, type Changed, call, type Difference, type Kind, type Page, type Project, reportAddress, search, type Variant } from './api'
import { ChooseOther, familyOf, inOrder, isBefore, useOther } from './Other'
import { Files, useFiles } from './Files'
import { Loading } from './Muncher'
import { type Reviews, useReviews, Verdict } from './reviews'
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
  const reviews = useReviews(from.project?.id, query)
  if (!other.loaded) return other.error ? <ErrorText error={other.error} /> : <Loading text="Looking for something to compare" />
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
      <ErrorText error={result.error ?? reviews.error} />
      {tab === 'files' ? <Files key={sides.key} sides={sides} reviews={reviews} /> : result.isPending ? <Loading text="Comparing the objects" /> : result.data && (
        tab === 'settings' ? <Settings data={result.data} names={sides.names} reviews={reviews} />
          : tab === 'tables' ? <Tables data={result.data} names={sides.names} />
          : <Objects kinds={result.data.objects} sides={sides} reviews={reviews} />)}
    </div>
  )
}

const differing = (k: Kind) => (Object.keys(STATES) as Change[]).reduce((all, state) => all + k[state], 0)
const has = (text: string, words: string) => words.toLowerCase().split(/\s+/).every((word) => text.toLowerCase().includes(word))

function Settings({ data, names, reviews }: { data: Difference; names: [string, string]; reviews: Reviews }) {
  const [words, setWords] = useState('')
  const macros = data.macros.filter((m) => has(`${m.module} ${m.name}`, words))
  const none = <span className="muted">not there</span>
  if (!data.macros.length) return <p className="empty">All settings are the same.</p>
  return (
    <>
      <div className="tools"><SearchField value={words} onChange={setWords} label="Filter by name" /><span className="muted">{plural(macros.length, 'define')} with another value</span></div>
      <table className="plain"><thead><tr><th>Module</th><th>Name</th>{names.map((n) => <th key={n}>{n}</th>)}<th>Review</th></tr></thead>
        <tbody>{macros.slice(0, 500).map((m) => (
          <tr key={`${m.module}.${m.name}`}><td>{m.module}</td><td className="mono">{m.name}</td><td className="mono">{m.a ?? none}</td><td className="mono">{m.b ?? none}</td>
            <td><Verdict reviews={reviews} kind="settings" entry={{ subject: `${m.module}.${m.name}`, print: m.print }} name={m.name} /></td></tr>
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

/** Both variants, and how the page calls them. */
export interface Sides { project: string; query: Record<string, string | undefined>; route: Route; other: Route; key: string; names: [string, string]
  /** Addresses of this comparison, and of two of its objects: the one before and the one after */
  page: (values: Record<string, string | undefined>) => string; pair: (id: string, a: number, b: number) => string }

function Objects({ kinds, sides, reviews }: { kinds: Kind[]; sides: Sides; reviews: Reviews }) {
  const { route } = sides
  const differs = (k: Kind) => differing(k) > 0
  const asked = kinds.find((k) => k.id === route.query.get('id'))
  const chosen = asked ?? kinds.find((k) => k.id === 'Overview.Events' && differs(k)) ?? kinds.find(differs)
  const state = asked ? route.query.get('state') ?? '' : ''
  const review = asked ? route.query.get('review') ?? '' : ''
  const to = (id: string, only?: string, said?: string) => sides.page({ id, state: only, review: said })
  return (
    <>
      <p className="muted">Found again by their name. A number that only moved, because another object came before it, is no change. One with another name counts as renamed if it kept its DTC code, its CAN ID or its persistent ID, or if its name and its values are close.</p>
      <table className="plain counts">
        <thead><tr><th>Kind</th>{Object.values(STATES).map((text) => <th key={text} className="right">{text}</th>)}<th className="right">Same</th><th className="right">Reviewed</th></tr></thead>
        <tbody>{kinds.map((k) => (
          <tr key={k.id} className={k.id === chosen?.id ? 'current' : undefined}>
            <td>{differs(k) ? <a href={to(k.id)} aria-current={k.id === chosen?.id || undefined}>{k.title}</a> : k.title}</td>
            {(Object.keys(STATES) as Change[]).map((s) => <td key={s} className="right">{k[s] ? <a href={to(k.id, s)}>{number(k[s])}</a> : <span className="muted">0</span>}</td>)}
            <td className="right muted">{number(k.same)}</td>
            <td className="right">{differs(k) ? <Done said={reviews.counts[k.id]} all={differing(k)} bad={to(k.id, undefined, 'bad')} /> : null}</td>
          </tr>
        ))}</tbody>
      </table>
      {chosen && <Changes key={`${chosen.id} ${state} ${review}`} kind={chosen} state={state} review={review} sides={sides} reviews={reviews} to={(said) => to(chosen.id, state, said)} />}
    </>
  )
}

const Done = ({ said = { ok: 0, bad: 0 }, all, bad }: { said?: { ok: number; bad: number }; all: number; bad: string }) => (
  <>{said.bad > 0 && <><a className="error-text" href={bad}>{number(said.bad)} not OK</a>{', '}</>}<span className="muted">{number(said.ok + said.bad)} of {number(all)}</span></>
)
const REVIEWS = { '': 'All', open: 'Open', bad: 'Not OK', ok: 'OK' }

function Changes({ kind, state, review, sides, reviews, to }: { kind: Kind; state: string; review: string; sides: Sides; reviews: Reviews; to: (review: string) => string }) {
  const [q, setQ] = useState('')
  const [limit, setLimit] = useState(STEP)
  const found = useQuery({
    // With a filter for the reviews, each new one changes the list
    queryKey: ['compare', sides.project, sides.query, kind.id, state, q, limit, review, review && JSON.stringify(reviews.counts[kind.id])],
    queryFn: () => call<Page<Changed>>(`/projects/${sides.project}/compare/objects${search({ ...sides.query, id: kind.id, state, review, q, limit })}`),
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  })
  const rows = found.data?.rows ?? []
  const only = (side: 'a' | 'b') => kind.missing.filter((m) => m.only === side).map((m) => m.symbol).join(', ')
  return (
    <section className="changes" aria-label={kind.title}>
      <div className="tools">
        <h3>{kind.title}{state && `: ${STATES[state as Change]?.toLowerCase()}`}</h3>
        <SearchField value={q} onChange={(text) => { setQ(text); setLimit(STEP) }} label="Filter by name or value" />
        <div className="switch" role="group" aria-label="Reviewed">{Object.entries(REVIEWS).map(([key, text]) => <button key={key} aria-pressed={review === key} onClick={() => go(to(key), true)}>{text}</button>)}</div>
        <span className="muted">{found.data && plural(found.data.total, 'object')}</span>
      </div>
      {only('a') && <p className="warned small">Not compared, because only the first one has it: {only('a')}.</p>}
      {only('b') && <p className="warned small">Not compared, because only the second one has it: {only('b')}.</p>}
      <ErrorText error={found.error} />
      {found.isPending && <Loading small text="Loading the changes" />}
      {found.data?.total === 0 && <p className="empty">{review && !q ? `Nothing here is ${REVIEWS[review as keyof typeof REVIEWS].replace(/^[ON](?=[a-z])/, (c) => c.toLowerCase())}.` : 'Nothing that differs has this.'}</p>}
      {rows.length > 0 && (
        <table className="plain">
          <thead><tr><th>Name</th><th>State</th><th>Differences</th><th>Review</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={`${r.a} ${r.b}`} className={reviews.of(kind.id, r)?.state === 'ok' ? 'done' : undefined}>
              <td><a href={r.a !== null && r.b !== null ? sides.pair(kind.id, r.a, r.b) : r.a !== null ? tableHref(sides.route, kind.id, r.a) : tableHref(sides.other, kind.id, r.b!)}><Breakable text={r.name} />{r.to && <> <Arrow /> <Breakable text={r.to} /></>}</a>{r.why && <div className="muted small">{r.why}</div>}</td>
              <td><span className={`chip ${r.state}`}>{STATES[r.state]}</span></td>
              <td><Values id={kind.id} row={r} /></td>
              <td className="review-cell"><Verdict reviews={reviews} kind={kind.id} entry={r} name={r.name} /></td>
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


/** Several files can say the same thing about an object. Here, the first one is enough. */
function Values({ id, row }: { id: string; row: Changed }) {
  const changes = new Map<string, Changed['changes'][number]>()
  for (const change of row.changes) {
    // The array with the codes says the same once more
    const isCode = /^Dem_Cfg_CalibDtc_/.test(change.symbol) && changes.has('DTC code')
    const label = isCode ? 'DTC code' : labelIn(id, change.symbol, change.name)
    if (!changes.has(label)) changes.set(label, change)
  }
  const [all, setAll] = useState(false)
  const none = <span className="muted">nothing</span>
  const some = all ? [...changes] : [...changes].slice(0, FEW)
  return (
    <dl className="values">
      {some.map(([label, { a, b }]) => (
        <Fragment key={label}><dt>{label}</dt><dd>{a === null ? none : <Breakable text={a} />} <Arrow label="is now" /> <strong>{b === null ? none : <Breakable text={b} />}</strong></dd></Fragment>
      ))}
      {changes.size > some.length && <dd className="more"><button className="link" onClick={() => setAll(true)}>and {changes.size - FEW} more</button></dd>}
    </dl>
  )
}
