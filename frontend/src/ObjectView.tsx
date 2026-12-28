import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { type Cell, call, type Index, type Page, type Places, type Related, type Row, search, type Table } from './api'
import { hex, shown, titleOf } from './cells'
import { Loading } from './Muncher'
import { href, type Route, tableHref } from './route'
import { type Fact, type From, ownName, topicsOf, type Topic } from './topics'
import { Arrow, Breakable, CopyButton, ErrorText, fileName, number, plural, TextLink } from './ui'

type Show = (place: { file: string; line: number }) => void
interface Props { path: string; route: Route; data: Index; table: Table; position: number; show: Show }

/** One object, such as a diagnostic event, with what all files say about it. */
export function ObjectView({ path, route, data, table, position, show }: Props) {
  const found = useQuery({
    queryKey: [path, 'row', table.id, position],
    queryFn: () => call<Page<Row>>(`${path}/table${search({ id: table.id, offset: position, limit: 1 })}`),
    staleTime: Infinity,
  })
  const [byFile, setByFile] = useState(() => localStorage.getItem('object-view') === 'file')
  const row = found.data?.rows[0]
  const page = useMemo(() => row && topicsOf(table, row), [table, row])
  if (found.error) return <ErrorText error={found.error} />
  if (!row) return found.data ? <p className="empty">This object is not in this variant.</p> : <Loading text="Opening the object" />
  // What only this object has comes first, then what it shares with others
  const groups = table.groups.map((group, i) => ({ group, i, origin: row.o?.[i] })).filter(({ i }) => i > 0)
  const there = groups.filter(({ origin }) => origin).sort((a, b) => Number(b.group.own) - Number(a.group.own))
  const files = new Set(there.map(({ origin }) => origin![2]))
  const step = (by: number, text: string) => (position + by >= 0 && position + by < table.rows
    ? <a className="button" href={tableHref(route, table.id, position + by)}>{text}</a>
    : <button disabled>{text}</button>)
  const choose = (file: boolean) => { setByFile(file); localStorage.setItem('object-view', file ? 'file' : 'topic') }
  return (
    <div className="page object">
      <div className="tools">
        <a className="back" href={href(route.project, route.variant, 'table', { id: table.id, q: route.query.get('q') ?? '' })}><Arrow back />{table.title}</a>
        <span className="spacer" />
        <a className="button" href={href(route.project, route.variant, 'graph', { id: table.id, row: position })}>Graph</a>
        <a className="button" href={href(route.project, route.variant, 'pair', { id: table.id, row: position })}>Compare with…</a>
        {step(-1, 'Previous')}{step(1, 'Next')}
      </div>
      <header>
        <h1 className="wrap">{row.n || `No. ${row.i}`}</h1>
        <p className="muted">No. {row.i}, put together from {plural(files.size, 'file')}</p>
      </header>
      {page && <Top facts={page.top} route={route} />}
      {page && (
        <div className="switch" role="group" aria-label="Order">
          <button aria-pressed={!byFile} onClick={() => choose(false)}>By topic</button>
          <button aria-pressed={byFile} onClick={() => choose(true)}>By file</button>
        </div>
      )}
      {page && !byFile ? <Topics topics={page.topics} route={route} data={data} show={show} /> : (
        <>
          {!page && <section className="topic"><Attributes table={table} row={row} group={0} route={route} data={data} className="facts-list" /></section>}
          <div className="parts">
            {there.map(({ group, i, origin }) => (
              <section key={i} aria-label={`${group.title} ${group.symbol}`}>
                <h2 className="wrap">{origin![0] ? <a href={tableHref(route, origin![0], origin![1] ?? undefined)}><Breakable text={group.symbol} /></a> : <Breakable text={group.symbol} />}</h2>
                <p className="muted small">
                  <button className="link" title={origin![2]} onClick={() => show({ file: origin![2], line: Math.max(1, origin![3]) })}>{fileName(origin![2])}:{origin![3]}</button>
                  {' · '}{group.how}
                </p>
                <Attributes table={table} row={row} group={i} route={route} data={data} />
              </section>
            ))}
          </div>
        </>
      )}
      <Connections path={path} route={route} data={data} table={table} position={position} show={show} />
      <InFiles key={`${table.id} ${position}`} path={path} table={table} position={position} show={show} />
    </div>
  )
}

/** The few values that people open the page for. */
export function Top({ facts, route }: { facts: Fact[]; route: Route }) {
  return (
    <dl className="top-facts">
      {facts.map(({ label, values }) => {
        const { cell } = values[0]!
        const { text, more } = shown(cell)
        const brief = text.replace(/^DEM_[A-Z]+_IDX_/, '') // the label says this already
        return (
          <div key={label}>
            <dt>{label}</dt>
            <dd title={more ? `${text} = ${more}` : text}>{cell.to ? <TextLink to={tableHref(route, cell.to[0], cell.to[1])}><Breakable text={brief} /></TextLink> : <Breakable text={brief} />}</dd>
          </div>
        )
      })}
    </dl>
  )
}

export function Topics({ topics, route, data, show }: { topics: Topic[]; route: Route; data: Index; show: Show }) {
  return topics.map(({ title, facts }) => (
    <section key={title} className="topic" aria-label={title}>
      <h2>{title}</h2>
      <dl>
        {facts.map(({ label, values }) => (
          <div key={label}>
            <dt><Breakable text={label} /></dt>
            {values.map(({ cell, from }, i) => (
              <dd key={i}><div><CellText brief cell={cell} route={route} data={data} /></div><Sources from={from} show={show} /></dd>
            ))}
          </div>
        ))}
      </dl>
    </section>
  ))
}

/** Quiet, because each value has at least one. */
export function Sources({ from, show }: { from: From[]; show: Show }) {
  return (
    <div className="sources">
      {from.map((f) => <button key={`${f.file}:${f.line}`} className="link" title={`${f.name}\n${f.file}`} onClick={() => show(f)}>{fileName(f.file)}:{f.line}</button>)}
    </div>
  )
}

function Attributes({ table, row, group, route, data, className }: { table: Table; row: Row; group: number; route: Route; data: Index; className?: string }) {
  return (
    <dl className={`attributes ${className ?? ''}`}>
      {table.columns.map((column, i) => column.group === group && row.c[i] && (
        <div key={column.name}>
          <dt title={column.note || undefined}><Breakable text={ownName(column.name, table.groups[group]?.symbol)} /></dt>
          <dd><CellText cell={row.c[i]} route={route} data={data} /></dd>
        </div>
      ))}
    </dl>
  )
}

const FEW = 20

/** A value with its meaning, and the way to what it means. Brief: other ways to write a number are only in its title. */
export function CellText({ cell, route, data, brief }: { cell: Cell; route: Route; data: Index; brief?: boolean }) {
  const [all, setAll] = useState(false)
  if (cell.links) {
    const some = all ? cell.links : cell.links.slice(0, FEW)
    return (
      <>
        <ul className="names">{some.map(([name, table, row], i) => <li key={i}>{table ? <TextLink to={tableHref(route, table, row)}><Breakable text={name} /></TextLink> : name}</li>)}</ul>
        {some.length < cell.links.length && <button className="link" onClick={() => setAll(true)}>and {number(cell.links.length - FEW)} more</button>}
        {cell.links.length > 1 && <CopyButton className="link copy" text={cell.links.map(([name]) => name).join('\n')} label={`Copy all ${number(cell.links.length)}`} />}
      </>
    )
  }
  const { text, more } = shown(cell)
  if (cell.to && cell.t === 'text') return <TextLink to={tableHref(route, cell.to[0], cell.to[1])}><Breakable text={text} /></TextLink>
  const other = hex(cell.v)
  if (brief && !cell.to && (cell.t === 'int' || cell.t === 'expression')) {
    return <span title={[more, other].filter((form) => form && form.toLowerCase() !== text.toLowerCase()).join(' = ') || undefined}>{text}</span>
  }
  return (
    <>
      <Breakable text={text} />{more && <span className="muted"> = {more}</span>}{other && !text.toLowerCase().includes(other.toLowerCase()) && <span className="muted"> = {other}</span>}
      {cell.to && <a className="target" href={tableHref(route, cell.to[0], cell.to[1])}><Arrow /> {titleOf(data, cell.to[0])}, {cell.to[1]}</a>}
    </>
  )
}

/** The objects that a row is about, and all values in other tables that mean it. */
export function Connections({ path, route, data, table, position, show }: Props) {
  const found = useQuery({
    queryKey: [path, 'related', table.id, position],
    queryFn: () => call<Related>(`${path}/related${search({ id: table.id, row: position })}`),
    staleTime: Infinity,
  })
  if (found.error) return <ErrorText error={found.error} />
  if (!found.data) return <Loading small text="Following the links" />
  const { objects, used, used_total } = found.data
  return (
    <>
      {objects.length > 0 && (
        <section className="connections">
          <h2>Part of</h2>
          <ul>{objects.map((o) => <li key={`${o.table} ${o.row}`}><a href={tableHref(route, o.table, o.row)}>{o.name || `No. ${o.row}`}</a> <span className="muted">{titleOf(data, o.table)}</span></li>)}</ul>
        </section>
      )}
      {used.length > 0 && (
        <section className="connections">
          <h2>Used by</h2>
          <ul className="uses">{used.map((u) => (
            <li key={`${u.table} ${u.row} ${u.column}`}>
              {u.objects.length > 0
                ? <span>{u.objects.map((o, i) => <span key={`${o.table} ${o.row}`}>{i > 0 && ', '}<a href={tableHref(route, o.table, o.row)}><Breakable text={o.name || `No. ${o.row}`} /></a></span>)}</span>
                : <a href={tableHref(route, u.table, u.row)}><Breakable text={u.name || `No. ${u.index}`} /></a>}
              <span className="muted small">
                in <a href={tableHref(route, u.table, u.row)}>{titleOf(data, u.table)}</a>{u.column !== 'value' && `, ${u.column}`}
                {u.file && <>{' · '}<button className="link" title={u.file} onClick={() => show({ file: u.file, line: Math.max(1, u.line) })}>{fileName(u.file)}:{u.line}</button></>}
              </span>
            </li>
          ))}</ul>
          {used_total > used.length && <p className="muted small">These are the first {number(used.length)} of {number(used_total)}.</p>}
        </section>
      )}
    </>
  )
}

/** Only when asked for, because it reads all files. */
function InFiles({ path, table, position, show }: { path: string; table: Table; position: number; show: Show }) {
  const [wanted, setWanted] = useState(false)
  const found = useQuery({
    queryKey: [path, 'places', table.id, position],
    queryFn: () => call<Places>(`${path}/places${search({ id: table.id, row: position })}`),
    enabled: wanted,
    staleTime: Infinity,
  })
  const shownLines = found.data?.files.reduce((sum, f) => sum + f.lines.length, 0) ?? 0
  return (
    <section className="connections">
      <h2>The name in all files</h2>
      {!wanted && <p><button onClick={() => setWanted(true)}>Find it in all files</button></p>}
      {wanted && found.isPending && <Loading small text="Reading all files" />}
      <ErrorText error={found.error} />
      {found.data && (
        <>
          <p className="muted small">
            {plural(found.data.total, 'line')}, also in code and comments that are in no table.
            {shownLines < found.data.total && ` Here are ${number(shownLines)} of them.`}
          </p>
          {found.data.files.map((f) => (
            <div key={f.file} className="found-file">
              <h3 className="wrap" title={f.file}>{fileName(f.file)}</h3>
              <ul>{f.lines.map((l) => <li key={l.line}><button className="link mono" onClick={() => show({ file: f.file, line: l.line })}><span className="line-number">{l.line}</span>{l.text}</button></li>)}</ul>
            </div>
          ))}
        </>
      )}
    </section>
  )
}
