import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { type Cell, call, type Index, type Page, type Places, type Related, type Row, search, type Table } from './api'
import { hex, shown, titleOf } from './cells'
import { href, type Route, tableHref } from './route'
import { ErrorText, fileName, number, plural } from './ui'

type Show = (place: { file: string; line: number }) => void
interface Props { path: string; route: Route; data: Index; table: Table; position: number; show: Show }

/** One object, such as a diagnostic event, with what all files say about it. */
export function ObjectView({ path, route, data, table, position, show }: Props) {
  const found = useQuery({
    queryKey: [path, 'row', table.id, position],
    queryFn: () => call<Page<Row>>(`${path}/table${search({ id: table.id, offset: position, limit: 1 })}`),
    staleTime: Infinity,
  })
  const row = found.data?.rows[0]
  if (found.error) return <ErrorText error={found.error} />
  if (!row) return found.data ? <p className="empty">This object is not in this variant.</p> : null
  // What only this object has comes first, then what it shares with others
  const groups = table.groups.map((group, i) => ({ group, i, origin: row.o?.[i] })).filter(({ i }) => i > 0)
  const there = groups.filter(({ origin }) => origin).sort((a, b) => Number(b.group.own) - Number(a.group.own))
  const files = new Set(there.map(({ origin }) => origin![2]))
  const step = (by: number, text: string) => position + by >= 0 && position + by < table.rows && <a href={tableHref(route, table.id, position + by)}>{text}</a>
  return (
    <div className="page object">
      <div className="line">
        <p><a href={href(route.project, route.variant, 'table', { id: table.id, q: route.query.get('q') ?? '' })}>← {table.title}</a></p>
        <span className="spacer" />{step(-1, 'Previous')}{step(1, 'Next')}
      </div>
      <h1 className="wrap">{row.n || `No. ${row.i}`}</h1>
      <p className="muted">No. {row.i}, put together from {plural(files.size, 'file')}</p>
      <Attributes table={table} row={row} group={0} route={route} data={data} className="facts-list" />
      <div className="parts">
        {there.map(({ group, i, origin }) => (
          <section key={i} aria-label={`${group.title} ${group.symbol}`}>
            <h2 className="wrap">{origin![0] ? <a href={tableHref(route, origin![0], origin![1] ?? undefined)}>{group.symbol}</a> : group.symbol}</h2>
            <p className="muted small">
              <button className="link" title={origin![2]} onClick={() => show({ file: origin![2], line: Math.max(1, origin![3]) })}>{fileName(origin![2])}:{origin![3]}</button>
              {' · '}{group.how}
            </p>
            <Attributes table={table} row={row} group={i} route={route} data={data} />
          </section>
        ))}
      </div>
      <Connections path={path} route={route} data={data} table={table} position={position} show={show} />
      <InFiles key={`${table.id} ${position}`} path={path} table={table} position={position} show={show} />
    </div>
  )
}

function Attributes({ table, row, group, route, data, className }: { table: Table; row: Row; group: number; route: Route; data: Index; className?: string }) {
  return (
    <dl className={`attributes ${className ?? ''}`}>
      {table.columns.map((column, i) => column.group === group && row.c[i] && (
        <div key={column.name}>
          <dt title={column.note || undefined}>{ownName(column.name, table.groups[group]?.symbol)}</dt>
          <dd><CellText cell={row.c[i]} route={route} data={data} /></dd>
        </div>
      ))}
    </dl>
  )
}

/** The table needs the array in front of a name that several have. Below the name of the array it says nothing. */
const ownName = (name: string, symbol = '') => (symbol && name.startsWith(`${symbol}.`) ? name.slice(symbol.length + 1) : name)

const FEW = 20

/** A value with its meaning, and the way to what it means. */
export function CellText({ cell, route, data }: { cell: Cell; route: Route; data: Index }) {
  const [all, setAll] = useState(false)
  if (cell.links) {
    const some = all ? cell.links : cell.links.slice(0, FEW)
    return (
      <>
        {some.map(([name, table, row], i) => <span key={i}>{i > 0 && ', '}{table ? <a href={tableHref(route, table, row)}>{name}</a> : name}</span>)}
        {some.length < cell.links.length && <>{' '}<button className="link" onClick={() => setAll(true)}>and {number(cell.links.length - FEW)} more</button></>}
      </>
    )
  }
  const { text, more } = shown(cell)
  if (cell.to && cell.t === 'text') return <a href={tableHref(route, cell.to[0], cell.to[1])}>{text}</a>
  const other = hex(cell.v)
  return (
    <>
      {text}{more && <span className="muted"> = {more}</span>}{other && !text.toLowerCase().includes(other.toLowerCase()) && <span className="muted"> = {other}</span>}
      {cell.to && <a className="target" href={tableHref(route, cell.to[0], cell.to[1])}>→ {titleOf(data, cell.to[0])}, {cell.to[1]}</a>}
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
  if (!found.data) return null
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
          <ul>{used.map((u) => (
            <li key={`${u.table} ${u.row} ${u.column}`}>
              <a href={tableHref(route, u.table, u.row)}>{titleOf(data, u.table)}, {u.name || `No. ${u.index}`}</a> <span className="muted">{u.column}</span>
              {u.file && <> <button className="link small" title={u.file} onClick={() => show({ file: u.file, line: Math.max(1, u.line) })}>{fileName(u.file)}:{u.line}</button></>}
              {u.objects.map((o) => <span key={`${o.table} ${o.row}`} className="muted">{', part of '}<a href={tableHref(route, o.table, o.row)}>{o.name || `No. ${o.row}`}</a></span>)}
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
      {wanted && found.isPending && <p className="muted">Reading the files…</p>}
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
