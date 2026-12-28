import { keepPreviousData, useQueries, useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { call, type Found, type Index, type ModuleLink, type Neighbours, type Page, type Row, search, type Thing, type Way } from './api'
import { Canvas } from './Canvas'
import { arrange, countOf, drawn, FEW, type GraphNode, groups, keyOf, kindOf, nameOf, placeOf, sizeOf } from './graph'
import { Loading } from './Muncher'
import { CellText } from './ObjectView'
import { go, href, type Route, tableHref } from './route'
import { Breakable, CopyButton, ErrorText, number, plural, SearchField, TextLink } from './ui'

const MOST_AT_ONCE = 40 // nodes that one click opens

interface Props { path: string; route: Route; data: Index }

/** What hangs together, as a drawing: around one object, or all modules to begin with. */
export default function GraphView({ path, route, data }: Props) {
  const [id, row] = [route.query.get('id'), route.query.get('row')]
  const there = id !== null && row !== null && data.tables.some((t) => t.id === id)
  if (row !== null && !there) return <p className="empty">This object is not in this variant.</p>
  const key = there ? keyOf({ table: id, row: Number(row) }) : ''
  return there ? <Around key={`${key} ${route.query.get('to') ?? ''}`} focus={key} path={path} route={route} data={data} /> : <Modules path={path} route={route} data={data} />
}

export const graphHref = (route: Route, { table, row }: { table: string; row: number }) => href(route.project, route.variant, 'graph', { id: table, row })

/** One object and its neighbours, and theirs as far as somebody opens them. */
function Around({ focus, path, route, data }: Props & { focus: string }) {
  // In the address, so that a link shows the same graph
  const asked = route.query.get('open') ?? ''
  const open = useMemo(() => new Set(asked.split('|').filter(placeOf)), [asked])
  const goal = route.query.get('to') ?? ''
  const target = placeOf(goal)
  const [finding, setFinding] = useState(false)
  const [more, setMore] = useState<Record<string, number>>({})
  const [hidden, setHidden] = useState<Set<string>>(new Set())
  const [selected, setSelected] = useState(focus)
  const [keep, setKeep] = useState(focus) // the node that was used last
  const keys = [focus, ...[...open].filter((key) => key !== focus)]
  const start = placeOf(focus)!
  const found = useQuery({
    queryKey: [path, 'way', focus, goal], enabled: !!target, staleTime: Infinity,
    queryFn: () => call<Way>(`${path}/way${search({ id: start.table, row: start.row, to: target!.table, to_row: target!.row })}`),
  })
  const way = found.data?.steps
  const { answers, error, waiting } = useQueries({
    queries: keys.map((key) => neighboursOf(path, key)),
    combine: (results) => ({
      answers: new Map(results.flatMap((r, i) => (r.data ? [[keys[i]!, r.data] as const] : []))),
      error: results.find((r) => r.error)?.error, waiting: results.some((r) => r.isPending),
    }),
  })
  const { nodes, edges } = useMemo(() => drawn(focus, open, answers, more, hidden, way), [focus, open, answers, more, hidden, way])
  const drawing = useMemo(() => arrange(nodes.map((n) => ({ key: n.key, ...(n.rest ? { width: 150, height: 32 } : sizeOf(n.name, kindOf(n.thing!.table, data.tables))) })), edges), [nodes, edges, data])
  const byKey = useMemo(() => new Map(nodes.map((n) => [n.key, n])), [nodes])
  const kinds = useMemo(() => {
    const found = new Map<string, number>()
    const seen = new Set<string>()
    for (const [key, { links }] of answers) if (!way?.length || open.has(key)) for (const l of links) if (!seen.has(keyOf(l))) { seen.add(keyOf(l)); found.set(l.table, (found.get(l.table) ?? 0) + 1) }
    return [...found]
  }, [answers, open, way])
  if (!answers.has(focus)) return error ? <ErrorText error={error} /> : <Loading text="Following the links" />
  if (found.isLoading) return <Loading text="Looking for the way" />

  const { table, row } = start
  const address = (keys: Iterable<string>, to = goal) => href(route.project, route.variant, 'graph', { id: table, row, to, open: [...keys].join('|') })
  const closed = nodes.filter((n) => !n.rest && !n.open && n.others > 0).slice(0, MOST_AT_ONCE)
  const toggle = (key: string) => {
    const next = new Set(open)
    if (!next.delete(key)) next.add(key)
    setKeep(key)
    setSelected(key)
    go(address(next), true)
  }
  const chosen = byKey.has(selected) ? selected : focus
  const node = (key: string) => {
    const one = byKey.get(key)
    return one && <Node node={one} data={data} focus={key === focus} fixed={key === focus && !way?.length} chosen={key === chosen} onChoose={() => setSelected(key)} onToggle={() => toggle(key)}
      onMore={(group, count) => { setKeep(chosen); setMore((now) => ({ ...now, [group]: (now[group] ?? FEW) + Math.min(count, 20) })) }} />
  }
  return (
    <div className="graph">
      <header className="graph-head">
        <div className="tools">
          <h1 className="wrap">{byKey.get(focus)?.name}</h1>
          <span className="muted">{kindOf(table, data.tables)} and what hangs together with it</span>
          <span className="spacer" />
          {closed.length > 0 && <button onClick={() => { setKeep(focus); go(address([...open, ...closed.map((n) => n.key)]), true) }}>Open all</button>}
          {open.size > 0 && <button onClick={() => { setKeep(focus); go(address([]), true) }}>Close all</button>}
          <button aria-expanded={finding} onClick={() => setFinding(!finding)}>Way to…</button>
          <a className="button" href={href(route.project, route.variant, 'graph')}>Another object</a>
        </div>
        {finding && <Find focus path={path} data={data} label="How is it connected to…" not={focus} to={(key) => address([], key)} />}
        {found.data && (
          <div className="tools graph-way">
            {way?.length
              ? <p><strong>{plural(way.length, 'step')}:</strong> {byKey.get(focus)?.name}{way.map((step) => <span key={keyOf(step)}> <span className="muted">{step.away ? `${step.label} →` : `← ${step.label}`}</span> <button className="link" onClick={() => setSelected(keyOf(step))}>{nameOf(step)}</button></span>)}</p>
              : <p>{goal === focus ? 'This is the same object.' : found.data.stopped ? `${nameOf(found.data.to)} is too far away to find the way to it.` : `Nothing connects it with ${nameOf(found.data.to)}.`}</p>}
            <a className="button" href={address([], '')}>Without the way</a>
          </div>
        )}
        <ErrorText error={found.error} />
        <div className="tools small">
          {kinds.length > 0 && <span className="muted">Show</span>}
          {kinds.map(([kind, count]) => (
            <label key={kind} className="check"><input type="checkbox" checked={!hidden.has(kind)} onChange={() => setHidden((now) => { const next = new Set(now); if (!next.delete(kind)) next.add(kind); return next })} />{kindOf(kind, data.tables)} <span className="badge">{number(count)}</span></label>
          ))}
          {kinds.length === 0 && !way?.length && <span className="muted">Nothing else points to it, and it points to nothing.</span>}
          {waiting && <Loading small text="Following the links" />}
        </div>
        <ErrorText error={error} />
      </header>
      <div className="graph-body">
        <Canvas drawing={drawing} keep={keep} lit={chosen} label="Graph" file={`Graph ${byKey.get(focus)?.name}`} textOf={(key) => {
          const { rest, thing, name } = byKey.get(key)!
          return rest ? { name: `and ${number(rest.count)} more`, look: 'rest' } : { above: kindOf(thing!.table, data.tables), name, look: key === focus || key === goal ? 'focus' : undefined }
        }}>{node}</Canvas>
        <About key={chosen} path={path} route={route} data={data} at={chosen} focus={focus} />
      </div>
    </div>
  )
}

const neighboursOf = (path: string, key: string) => {
  const { table, row } = placeOf(key)!
  return { queryKey: [path, 'neighbours', table, row], queryFn: () => call<Neighbours>(`${path}/neighbours${search({ id: table, row })}`), staleTime: Infinity }
}

function Node({ node, data, focus, fixed, chosen, onChoose, onToggle, onMore }: { node: GraphNode; data: Index; focus: boolean; /** Always open */ fixed: boolean; chosen: boolean; onChoose: () => void; onToggle: () => void; onMore: (group: string, count: number) => void }) {
  const { rest, thing, name, others, open } = node
  if (rest) return <button className="node-rest" title="Show more of them" onClick={() => onMore(rest.group, rest.count)}>and {number(rest.count)} more</button>
  return (
    <div className={`node${focus ? ' focus' : ''}${chosen ? ' chosen' : ''}`}>
      <button className="node-name" aria-pressed={chosen} onClick={onChoose}>
        <span className="muted small name">{kindOf(thing!.table, data.tables)}</span><span className="node-text"><Breakable text={name} /></span>
      </button>
      {!fixed && (others > 0 || open) && (
        <button className="node-open" aria-expanded={open} aria-label={open ? `Close ${name}` : `Open ${name}, which has ${number(others)} more`} title={open ? 'Take its neighbours away' : `Show ${plural(others, 'more neighbour')}`} onClick={onToggle}>{open ? '−' : `+${number(others)}`}</button>
      )}
    </div>
  )
}

/** What the chosen node is, and all its neighbours to read and to copy, also those that are not drawn. */
function About({ path, route, data, at, focus }: Props & { at: string; focus: string }) {
  const { table: id, row: position } = placeOf(at)!
  const table = data.tables.find((t) => t.id === id)
  const own = useQuery({ queryKey: [path, 'row', id, position], queryFn: () => call<Page<Row>>(`${path}/table${search({ id, offset: position, limit: 1 })}`), staleTime: Infinity })
  const near = useQuery(neighboursOf(path, at))
  const row = own.data?.rows[0]
  if (own.error ?? near.error) return <aside className="details"><ErrorText error={own.error ?? near.error} /></aside>
  if (!row || !near.data || !table) return <aside className="details" />
  const name = row.n || `No. ${row.i}`
  const facts = table.columns.flatMap((column, i) => {
    const cell = row.c[i]
    return cell && !cell.links && !cell.to && (!table.groups.length || column.group === 0) ? [{ column, cell }] : []
  }).slice(0, 12)
  return (
    <aside className="details" aria-label="The chosen one">
      <p className="muted small">{kindOf(id, data.tables)}</p>
      <h2 className="wrap"><Breakable text={name} /></h2>
      <div className="buttons graph-buttons">
        <a className="button" href={tableHref(route, id, position)}>Open its page</a>
        {at !== focus && <a className="button" href={graphHref(route, { table: id, row: position })}>Start from here</a>}
        <CopyButton text={name} label="Copy name" />
      </div>
      {facts.length > 0 && <dl>{facts.map(({ column, cell }) => <div key={column.name}><dt>{column.name}</dt><dd><CellText brief cell={cell} route={route} data={data} /></dd></div>)}</dl>}
      {[...groups(near.data.links)].map(([key, links]) => {
        const { label, away, table: other } = links[0]!
        return (
          <section key={key} className="near">
            <h3>{away ? <>{label} <span className="muted">→ {countOf(links.length, other, data.tables)}</span></> : <><span className="muted">{countOf(links.length, other, data.tables)} →</span> {label}</>}</h3>
            <List links={links} route={route} />
          </section>
        )
      })}
      {near.data.total > near.data.links.length && <p className="muted small">These are the first {number(near.data.links.length)} of {number(near.data.total)}.</p>}
    </aside>
  )
}

function List({ links, route }: { links: (Thing & { index: number })[]; route: Route }) {
  const [all, setAll] = useState(false)
  const some = all ? links : links.slice(0, FEW + 2)
  return (
    <>
      <ul className="names">{some.map((l) => <li key={keyOf(l)}><TextLink to={tableHref(route, l.table, l.row)}><Breakable text={nameOf(l)} /></TextLink></li>)}</ul>
      {some.length < links.length && <button className="link" onClick={() => setAll(true)}>and {number(links.length - some.length)} more</button>}
      {links.length > 1 && <CopyButton className="link copy" text={links.map(nameOf).join('\n')} label={`Copy all ${number(links.length)}`} />}
    </>
  )
}

/** A search for one object of the variant. `to` is where its name leads. */
function Find({ path, data, label, to, not, focus }: { path: string; data: Index; label: string; to: (key: string) => string; not?: string; focus?: boolean }) {
  const [words, setWords] = useState('')
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => { if (focus) box.current?.querySelector('input')?.focus() }, [focus])
  const wanted = words.trim().length >= 2
  const found = useQuery({
    queryKey: [path, 'search', words.trim()],
    queryFn: () => call<Found>(`${path}/search${search({ q: words.trim() })}`),
    enabled: wanted, placeholderData: keepPreviousData, staleTime: Infinity,
  })
  const objects = new Set(data.tables.filter((t) => t.groups.length).map((t) => t.id))
  const hits = wanted ? (found.data?.rows ?? []).filter((r) => objects.has(r.table) && keyOf(r) !== not).slice(0, 12) : []
  return (
    <div ref={box} className="graph-find">
      <div className="tools"><SearchField value={words} onChange={setWords} label={label} />{wanted && found.isPending && <Loading small text="Searching" />}</div>
      <ErrorText error={found.error} />
      {wanted && found.data && (hits.length
        ? <ul className="graph-hits">{hits.map((r) => <li key={keyOf(r)}><a href={to(keyOf(r))}><Breakable text={r.name || `No. ${r.row}`} /> <span className="muted small">{kindOf(r.table, data.tables)}</span></a></li>)}</ul>
        : <p className="muted">No object has this.</p>)}
    </div>
  )
}

/** Where to begin: how the modules use each other, and a search for the object. */
function Modules({ path, route, data }: Props) {
  const [chosen, setChosen] = useState('')
  const links = useQuery({ queryKey: [path, 'module-links'], queryFn: () => call<ModuleLink[]>(`${path}/modules/links`), staleTime: Infinity })
  const drawing = useMemo(() => {
    const edges = (links.data ?? []).map(({ from, to, count }) => ({ from, to, label: number(count), thick: 1 + Math.log10(count) * 1.5 }))
    const names = [...new Set(edges.flatMap((e) => [e.from, e.to]))]
    return names.length ? arrange(names.map((key) => ({ key, width: Math.max(120, key.length * 8 + 40), height: 54 })), edges) : null
  }, [links.data])
  const tables = (name: string) => plural(data.tables.filter((t) => t.module === name).length, 'table')
  const uses = links.data?.filter((l) => l.from === chosen) ?? []
  const used = links.data?.filter((l) => l.to === chosen) ?? []
  const about = data.modules.find((m) => m.name === chosen)
  const symbol = (id: string) => data.tables.find((t) => t.id === id)?.symbol ?? id
  const line = (name: string, { count, tables: between }: ModuleLink) => (
    <li key={name}>
      <button className="link" onClick={() => setChosen(name)}>{name}</button> <span className="muted">{plural(count, 'link')}</span>
      <ul className="between small">{between.map((t) => <li key={`${t.from} ${t.to}`}><TextLink to={tableHref(route, t.from)}><Breakable text={symbol(t.from)} /></TextLink> → <TextLink to={tableHref(route, t.to)}><Breakable text={symbol(t.to)} /></TextLink> <span className="muted">{number(t.count)}</span></li>)}</ul>
    </li>
  )
  return (
    <div className="graph">
      <header className="graph-head">
        <h1>Graph</h1>
        <p className="muted">Find an event, a DTC, a function, a CAN message or a signal, to see what hangs together with it. Below is how the modules use each other: an arrow from FiM to Dem says that FiM has values that mean something in Dem. A thicker line has more links.</p>
        <Find path={path} data={data} label="Name or number of an object" to={(key) => graphHref(route, placeOf(key)!)} />
        <ErrorText error={links.error} />
      </header>
      <div className="graph-body">
        {links.isPending ? <Loading text="Following the links" /> : links.error ? null : !drawing ? <p className="empty">No module points to another one here.</p> : (
          <Canvas drawing={drawing} keep="" lit={chosen} label="Modules" file={`Modules ${route.variant}`} textOf={(name) => ({ name, below: tables(name) })}>{(name) => (
            <div className={`node${name === chosen ? ' chosen' : ''}`}><button className="node-name" aria-pressed={name === chosen} onClick={() => setChosen(name)}><span className="node-text">{name}</span><span className="muted small">{tables(name)}</span></button></div>
          )}</Canvas>
        )}
        {drawing && (
          <aside className="details" aria-label="The chosen module">{!about ? <p className="muted">Choose a module to see what it uses, and what uses it. A module that is not here has no links that the files show.</p> : <>
            <h2>{about.name}</h2><p className="muted small">{about.about}</p>
            <div className="buttons graph-buttons"><a className="button" href={href(route.project, route.variant, 'module', { id: chosen })}>Open its page</a></div>
            {uses.length > 0 && <section className="near"><h3>Points to</h3><ul>{uses.map((l) => line(l.to, l))}</ul></section>}
            {used.length > 0 && <section className="near"><h3>Is used by</h3><ul>{used.map((l) => line(l.from, l))}</ul></section>}
          </>}</aside>
        )}
      </div>
    </div>
  )
}
