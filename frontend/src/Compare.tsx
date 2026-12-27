import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Fragment, useState } from 'react'
import { type Change, type Changed, call, type Difference, type Kind, type Page, type Project, search, type Variant } from './api'
import { ChooseOther, useOther } from './Other'
import { go, href, type Route, tableHref } from './route'
import { labelIn } from './topics'
import { Breakable, ErrorText, number, plural, SearchField } from './ui'

const STEP = 100
const FEW = 6
const STATES: Record<Change, string> = { changed: 'Changed', new: 'New', gone: 'Gone' }

/** This variant against another one, of this upload or of another one. */
export function Compare({ project, variant, route }: { project: Project; variant: Variant; route: Route }) {
  const other = useOther(route, project, variant, false)
  const [words, setWords] = useState('')
  const [all, setAll] = useState(false)
  const query = { a: variant.id, b: other.variant?.id, other: other.project?.id }
  const result = useQuery({
    queryKey: ['compare', project.id, query],
    queryFn: () => call<Difference>(`/projects/${project.id}/compare${search(query)}`),
    enabled: !!other.variant,
    staleTime: Infinity,
  })
  if (!other.loaded) return <ErrorText error={other.error} />
  if (!other.variant) return <div className="page"><h1>Compare</h1><p className="muted">This needs a second variant that was read. Upload other files on the first page, or choose another variant of this upload at the top.</p></div>
  const sides: Sides = { project: project.id, query, route, other: { ...route, project: other.project!.id, variant: other.variant.id } }
  const fits = (text: string) => words.toLowerCase().split(/\s+/).every((word) => text.toLowerCase().includes(word))
  const tables = result.data?.tables.filter((t) => (all || t.a !== t.b) && fits(t.id)) ?? []
  const macros = result.data?.macros.filter((m) => fits(m.name)) ?? []
  const size = (value: number | null) => (value === null ? <span className="muted">not there</span> : number(value))
  const [here, there] = other.project!.id === project.id ? [variant.name, other.variant.name] : [`${project.name}, ${variant.name}`, `${other.project!.name}, ${other.variant.name}`]
  return (
    <div className="page">
      <h1>Compare</h1>
      <div className="tools">
        <span><strong>{project.name}, {variant.name}</strong> with</span>
        <ChooseOther other={other} own={project} onChange={(p, v) => go(href(project.id, variant.id, 'compare', { in: p, with: v, id: route.query.get('id') ?? undefined }), true)} />
        <a className="button" href={href(other.project!.id, other.variant.id, 'compare', { in: project.id, with: variant.id, id: route.query.get('id') ?? undefined })}>Swap</a>
      </div>
      <ErrorText error={result.error} />
      {result.isPending && <p className="muted">Comparing…</p>}
      {result.data && (
        <>
          <Objects kinds={result.data.objects} sides={sides} />
          <h2>Settings and tables</h2>
          <div className="tools">
            <SearchField value={words} onChange={setWords} label="Filter by name" />
            <label className="check"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />Tables with the same size too</label>
          </div>
          <h3>Rows in the tables</h3>
          {tables.length ? (
            <table className="plain"><thead><tr><th>Table</th><th className="right">{here}</th><th className="right">{there}</th></tr></thead>
              <tbody>{tables.map((t) => <tr key={t.id}><td>{t.id}</td><td className="right">{size(t.a)}</td><td className="right">{size(t.b)}</td></tr>)}</tbody></table>
          ) : <p className="muted">All of these tables have the same number of rows.</p>}
          <h3>Settings that differ</h3>
          {macros.length ? (
            <table className="plain"><thead><tr><th>Module</th><th>Name</th><th>{here}</th><th>{there}</th></tr></thead>
              <tbody>{macros.slice(0, 500).map((m) => (
                <tr key={`${m.module}.${m.name}`}><td>{m.module}</td><td className="mono">{m.name}</td>
                  <td className="mono">{m.a ?? <span className="muted">not there</span>}</td><td className="mono">{m.b ?? <span className="muted">not there</span>}</td></tr>
              ))}</tbody></table>
          ) : <p className="muted">All of these settings are the same.</p>}
          {macros.length > 500 && <p className="muted">These are the first 500 of {number(result.data.macros_total)}. Filter by name to see others.</p>}
        </>
      )}
    </div>
  )
}

interface Sides { project: string; query: Record<string, string | undefined>; route: Route; other: Route }

function Objects({ kinds, sides }: { kinds: Kind[]; sides: Sides }) {
  const { route, query } = sides
  const differs = (k: Kind) => k.changed + k.new + k.gone > 0
  const asked = kinds.find((k) => k.id === route.query.get('id'))
  const chosen = asked ?? kinds.find((k) => k.id === 'Overview.Events' && differs(k)) ?? kinds.find(differs)
  const state = asked ? route.query.get('state') ?? '' : ''
  const to = (id: string, only?: string) => href(route.project, route.variant, 'compare', { in: query.other, with: query.b, id, state: only })
  return (
    <>
      <h2>Objects</h2>
      <p className="muted">Found again by their name. A number that only moved, because another object came before it, is no change.</p>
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
  const rows = found.data?.rows ?? []
  const only = (side: 'a' | 'b') => kind.missing.filter((m) => m.only === side).map((m) => m.symbol).join(', ')
  return (
    <section className="changes" aria-label={kind.title}>
      <div className="tools">
        <h3>{kind.title}{state && `: ${STATES[state as Change]?.toLowerCase()}`}</h3>
        <SearchField value={q} onChange={(text) => { setQ(text); setLimit(STEP) }} label="Filter by name or value" />
        <span className="muted">{found.data && plural(found.data.total, 'object')}</span>
      </div>
      {only('a') && <p className="warned small">Not compared, because only the first one has it: {only('a')}.</p>}
      {only('b') && <p className="warned small">Not compared, because only the second one has it: {only('b')}.</p>}
      <ErrorText error={found.error} />
      {found.data?.total === 0 && <p className="empty">Nothing that differs has this.</p>}
      {rows.length > 0 && (
        <table className="plain">
          <thead><tr><th>Name</th><th>What</th><th>Differences</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={`${r.a} ${r.b}`}>
              <td><a href={r.state === 'changed' ? pairHref(sides, kind.id, r.a!, r.b!) : r.a !== null ? tableHref(sides.route, kind.id, r.a) : tableHref(sides.other, kind.id, r.b!)}><Breakable text={r.name} /></a></td>
              <td className={`change ${r.state}`}>{STATES[r.state]}</td>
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

const pairHref = ({ route, query }: Sides, id: string, a: number, b: number) =>
  href(route.project, route.variant, 'pair', { id, row: a, in: query.other, with: query.b, to: b })

/** Several files can say the same thing about an object. Here, the first one is enough. */
function Values({ id, row }: { id: string; row: Changed }) {
  const changes = new Map<string, Changed['changes'][number]>()
  for (const change of row.changes) {
    const label = labelIn(id, change.symbol, change.name)
    if (!changes.has(label)) changes.set(label, change)
  }
  const none = <span className="muted">nothing</span>
  const some = [...changes].slice(0, FEW)
  return (
    <dl className="values">
      {some.map(([label, { a, b }]) => (
        <Fragment key={label}><dt>{label}</dt><dd>{a === null ? none : <Breakable text={a} />} <span aria-label="is now">→</span> <strong>{b === null ? none : <Breakable text={b} />}</strong></dd></Fragment>
      ))}
      {changes.size > FEW && <dd className="muted more">and {changes.size - FEW} more</dd>}
    </dl>
  )
}
