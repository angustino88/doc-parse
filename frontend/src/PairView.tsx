import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { type Changed, call, type Index, type Page, type Project, type Row, search, type Table, type Variant, variantPath } from './api'
import { Loading } from './Muncher'
import { CellText, Sources } from './ObjectView'
import { PairCode } from './PairCode'
import { ChooseOther, inOrder, isBefore, useOther } from './Other'
import { useReviews, Verdict } from './reviews'
import { go, href, type Route, tableHref } from './route'
import { pairs, placesOf, topicsOf, type Value } from './topics'
import { Arrow, Breakable, ErrorText, number } from './ui'
import type { Place } from './VariantPage'

const MOST = 12

interface Props { path: string; route: Route; data: Index; table: Table; project: Project; variant: Variant; position: number; show: (place: Place) => void }

const rowOf = (path: string, id: string, position: number) => ({
  queryKey: [path, 'row', id, position],
  queryFn: () => call<Page<Row>>(`${path}/table${search({ id, offset: position, limit: 1 })}`),
  staleTime: Infinity,
})

/** Two objects of one kind next to each other: of one variant, or of two uploads. */
export function PairView({ path, route, data, table, project, variant, position, show }: Props) {
  const other = useOther(route, project, variant, true)
  const otherPath = other.project && other.variant ? variantPath(other.project.id, other.variant.id) : path
  const elsewhere = otherPath !== path
  const index = useQuery({ queryKey: [otherPath, other.variant?.summary], queryFn: () => call<Index>(otherPath), enabled: elsewhere, staleTime: Infinity })
  const otherData = elsewhere ? index.data : data
  const otherTable = otherData?.tables.find((t) => t.id === table.id)
  const asked = route.query.get('to')
  const to = asked === null ? null : Number(asked)
  const one = useQuery(rowOf(path, table.id, position))
  const two = useQuery({ ...rowOf(otherPath, table.id, to ?? 0), enabled: to !== null && !!otherTable })
  const [a, b] = [one.data?.rows[0], to === null ? undefined : two.data?.rows[0]]
  const choose = (values: Record<string, string | number | undefined>) =>
    go(href(route.project, route.variant, 'pair', { id: table.id, row: position, in: other.project?.id, with: other.variant?.id, to: to ?? undefined, ...values }), true)

  // In another variant, the object with the same name is the one to start with
  const namesake = useQuery({
    queryKey: [otherPath, 'named', table.id, a?.n],
    queryFn: () => call<Page<Row>>(`${otherPath}/table${search({ id: table.id, q: a!.n, limit: 1000 })}`),
    enabled: elsewhere && to === null && !!a?.n && !!otherTable,
    staleTime: Infinity,
  })
  const named = namesake.data?.rows.filter((r) => r.n.toUpperCase() === a?.n.toUpperCase()) ?? []
  // A signal can be there twice, sent and received. This is its first value
  const found = (named.find((r) => r.c[0]?.r === a?.c[0]?.r) ?? named[0])?.p
  useEffect(() => { if (elsewhere && to === null && found !== undefined) choose({ to: found }) })

  if (one.error || other.error) return <ErrorText error={one.error ?? other.error} />
  if (!a || !other.loaded) return one.data && !a ? <p className="empty">This object is not in this variant.</p> : <Loading text="Opening the object" />
  // From an earlier version to a later one, as in the list of changes
  const older = isBefore(other.project, project)
  const otherRoute: Route = { ...route, project: other.project?.id, variant: other.variant?.id }
  return (
    <div className="page object">
      <div className="tools"><a className="back" href={tableHref(route, table.id, position)}><Arrow back />{a.n || `No. ${a.i}`}</a></div>
      <h1>Compare {table.title.replace(/^[A-Z](?=[a-z])/, (first) => first.toLowerCase())}</h1>
      <div className="pick">
        <div style={{ order: older ? 1 : 0 }}><span className="muted">{project.name}, {variant.name}</span><strong className="wrap">{a.n || `No. ${a.i}`}</strong></div>
        <div>
          <div className="tools"><ChooseOther other={other} own={project} onChange={(p, v) => choose({ in: p, with: v, to: undefined })} /></div>
          <Pick key={`${otherPath} ${to}`} path={otherPath} table={table} chosen={b} onChoose={(row) => choose({ to: row })} />
        </div>
      </div>
      <ErrorText error={two.error ?? index.error} />
      {to !== null && !b && two.isFetching && <Loading small text="Opening the other one" />}
      {b && elsewhere && other.project && other.variant && (
        <PairReview kind={table.id} {...(older
          ? { from: { project: other.project.id, variant: other.variant.id, row: b }, to: { project: project.id, variant: variant.id, row: a } }
          : { from: { project: project.id, variant: variant.id, row: a }, to: { project: other.project.id, variant: other.variant.id, row: b } })} />
      )}
      {otherData && !otherTable && <p className="empty">The other variant has no such objects.</p>}
      {elsewhere && to === null && namesake.data && found === undefined && <p className="muted">There is no {a.n} in the other variant. Choose another one.</p>}
      {b && otherTable && otherData && (
        <SideBySide {...sidesOf(older, {
          name: elsewhere ? `${project.name}, ${variant.name}` : '', table, row: a, route, data, show,
          code: { project: project.id, variant: variant.id, row: position },
        }, {
          name: elsewhere ? `${other.project!.name}, ${other.variant!.name}` : '', table: otherTable, row: b, route: otherRoute, data: otherData,
          show: (place) => show({ ...place, path: otherPath, open: href(otherRoute.project, otherRoute.variant, 'source', { file: place.file, line: place.line }) }),
          code: { project: other.project?.id ?? project.id, variant: other.variant?.id ?? variant.id, row: to! },
        })} whole={elsewhere ? (id) => href(route.project, route.variant, 'compare', { in: other.project?.id, with: other.variant?.id, tab: 'files', file: id }) : undefined} />
      )}
    </div>
  )
}

interface End { project: string; variant: string; row: Row }

/** The same review as in the list of changes, if it is one of these changes. */
function PairReview({ kind, from, to }: { kind: string; from: End; to: End }) {
  const query = { a: from.variant, b: to.variant, other: to.project }
  const reviews = useReviews(from.project, query)
  const found = useQuery({
    queryKey: ['compare', from.project, query, 'one', kind, from.row.n],
    queryFn: () => call<Page<Changed>>(`/projects/${from.project}/compare/objects${search({ ...query, id: kind, q: from.row.n, limit: 1000 })}`),
    staleTime: Infinity,
  })
  const entry = found.data?.rows.find((r) => r.a === from.row.p && r.b === to.row.p)
  return entry ? <section className="pair-review" aria-label="Review"><strong>Review</strong><Verdict key={entry.print} reviews={reviews} kind={kind} entry={entry} name={entry.name} /></section> : null
}

/** Finds the other object by its name. */
function Pick({ path, table, chosen, onChoose }: { path: string; table: Table; chosen?: Row; onChoose: (row: number) => void }) {
  const [words, setWords] = useState('')
  const [open, setOpen] = useState(!chosen)
  useEffect(() => { if (chosen) setOpen(false) }, [chosen])
  const found = useQuery({
    queryKey: [path, 'pick', table.id, words],
    queryFn: () => call<Page<Row>>(`${path}/table${search({ id: table.id, q: words, limit: MOST })}`),
    enabled: open,
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  })
  if (!open && chosen) return <div className="line"><strong className="wrap">{chosen.n || `No. ${chosen.i}`}</strong><button onClick={() => setOpen(true)}>Change</button></div>
  return (
    <div className="pick-list">
      <input type="search" aria-label="Find the other one" placeholder="Find the other one by name or value" value={words} onChange={(e) => setWords(e.target.value)} />
      <ul>{found.data?.rows.map((r) => <li key={r.p}><button className="link" onClick={() => onChoose(r.p)}><Breakable text={r.n || `No. ${r.i}`} /></button></li>)}</ul>
      {found.data && found.data.total > MOST && <p className="muted small">These are the first {MOST} of {number(found.data.total)}.</p>}
      {found.data?.total === 0 && <p className="muted small">Nothing has this.</p>}
    </div>
  )
}

interface Side { name: string; table: Table; row: Row; route: Route; data: Index; show: (place: Place) => void; code: { project: string; variant: string; row: number } }
const sidesOf = (swap: boolean, a: Side, b: Side) => { const [one, two] = inOrder(swap, a, b); return { one, two } }

function SideBySide({ one, two, whole }: { one: Side; two: Side; whole?: (file: string) => string }) {
  const [all, setAll] = useState(false)
  const topics = useMemo(() => {
    const [a, b] = [one, two].map(({ table, row }) => topicsOf(table, row)?.topics ?? placesOf(table, row)) as [ReturnType<typeof placesOf>, ReturnType<typeof placesOf>]
    const has = ({ table, data }: Side) => (symbol: string) => symbol.endsWith('…') || table.groups.some((g) => g.symbol === symbol) || data.tables.some((t) => t.symbol === symbol)
    return pairs(a, b, has(one), has(two))
  }, [one.table, one.row, one.data, two.table, two.row, two.data])
  const every = topics.flatMap((t) => t.pairs)
  const differ = every.filter((p) => !p.same).length
  const shownTopics = topics.map((t) => ({ ...t, pairs: t.pairs.filter((p) => all || !p.same) })).filter((t) => t.pairs.length > 0)
  const cells = (values: Value[], side: Side) => (values.length ? values.map(({ cell, from }, i) => (
    <div key={i}><CellText brief cell={cell} route={side.route} data={side.data} /><Sources from={from} show={side.show} /></div>
  )) : <span className="muted">not there</span>)
  return (
    <>
      <div className="tools">
        <span>{differ ? <><strong>{number(differ)}</strong> of {number(every.length)} differ</> : 'Both say the same.'}</span>
        <label className="check"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />Show what is the same too</label>
      </div>
      {shownTopics.length > 0 && (
        <table className="plain pair-table">
          <thead><tr><th>What</th>{[one, two].map((side, i) => <th key={i} className="wrap">{side.row.n || `No. ${side.row.i}`}{side.name && <div className="muted small">{side.name}</div>}</th>)}</tr></thead>
          {shownTopics.map(({ title, pairs: lines }) => (
            <tbody key={title}>
              <tr className="group-row"><th colSpan={3}>{title}</th></tr>
              {lines.map((p) => (
                <tr key={p.label} className={p.same ? undefined : 'differs'}>
                  <th scope="row">{!p.same && <span className="mark" title="Differs" aria-label="Differs">≠</span>}<Breakable text={p.label} /></th>
                  <td>{cells(p.a, one)}</td><td>{cells(p.b, two)}</td>
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      )}
      <PairCode project={one.code.project} all={all} one={one} two={two} whole={whole}
        query={{ a: one.code.variant, b: two.code.variant, other: two.code.project, id: one.table.id, row: one.code.row, to: two.code.row }} />
    </>
  )
}
