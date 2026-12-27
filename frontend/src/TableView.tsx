import { useQueries, useQuery } from '@tanstack/react-query'
import { useVirtualizer } from '@tanstack/react-virtual'
import { useEffect, useMemo, useRef, useState } from 'react'
import { type Cell, call, type Index, type Page, type Row, search, type Table, tableAddress } from './api'
import { shown } from './cells'
import { CellText, Connections } from './ObjectView'
import { go, href, type Route, tableHref } from './route'
import { ErrorText, fileName, number, plural, SearchField } from './ui'

const STEP = 200
const HEIGHT = 27

interface Props { path: string; route: Route; data: Index; table: Table; show: (place: { file: string; line: number }) => void }

export function TableView({ path, route, data, table, show }: Props) {
  const asked = route.query.get('row')
  const chosen = asked === null ? null : Number(asked)
  const q = route.query.get('q') ?? ''
  const [sort, setSort] = useState<{ column: number; down: boolean } | null>(null)
  const change = (values: Record<string, string | number | undefined>) =>
    go(href(route.project, route.variant, 'table', { id: table.id, q, row: chosen ?? undefined, ...values }), true)

  const scroller = useRef<HTMLDivElement>(null)
  const [total, setTotal] = useState(table.rows)
  const virtual = useVirtualizer({ count: total, getScrollElement: () => scroller.current, estimateSize: () => HEIGHT, overscan: 12 })
  const items = virtual.getVirtualItems()

  // Only the pages that can be seen, so that a jump to the end does not load all of the table
  const first = Math.floor((items[0]?.index ?? 0) / STEP)
  const last = Math.floor((items.at(-1)?.index ?? 0) / STEP)
  const numbers = Array.from({ length: last - first + 1 }, (_, i) => first + i)
  const { loaded, found, error } = useQueries({
    queries: numbers.map((page) => ({
      queryKey: [path, 'table', table.id, q, sort, page],
      queryFn: () => call<Page<Row>>(`${path}/table${search({ id: table.id, q, sort: sort?.column, down: sort?.down, offset: page * STEP, limit: STEP })}`),
      staleTime: Infinity,
    })),
    combine: (results) => {
      const loaded = new Map<number, Row>()
      results.forEach((result, i) => result.data?.rows.forEach((row, j) => loaded.set(numbers[i]! * STEP + j, row)))
      return { loaded, found: results.find((r) => r.data)?.data?.total, error: results.find((r) => r.error)?.error }
    },
  })
  useEffect(() => { if (found !== undefined) setTotal(found) }, [found])
  // Another filter or order starts at the top
  const order = `${q} ${sort?.column} ${sort?.down}`
  const before = useRef(order)
  useEffect(() => {
    if (before.current === order) return
    before.current = order
    scroller.current?.scrollTo({ top: 0 })
  }, [order])

  // Go to the row of the address, once for each row that is asked for
  const went = useRef<number | null>(null)
  useEffect(() => {
    if (chosen === null || q || sort || went.current === chosen) return
    went.current = chosen
    virtual.scrollToIndex(chosen, { align: 'center' })
  }, [chosen, q, sort, virtual])

  // From the first rows that came, and then always the same: columns that change while scrolling are hard to read
  const [sample, setSample] = useState<Row[]>([])
  useEffect(() => { if (!sample.length && loaded.size) setSample([...loaded.values()]) }, [sample, loaded])
  const grouped = table.arrays > 1
  const { named, second } = table
  const widths = useMemo(() => columnWidths(table, sample), [table, sample])
  const nameWidth = Math.min(420, sample.reduce((most, r) => Math.max(most, Math.max(r.n.length, r.m?.length ?? 0) * 7 + 24), 140))
  const template = [60, ...(grouped ? [260] : []), ...(named ? [nameWidth] : []), ...(second ? [nameWidth] : []), ...widths].map((w) => `${w}px`).join(' ')
  const full = 60 + (grouped ? 260 : 0) + (named ? nameWidth : 0) + (second ? nameWidth : 0) + widths.reduce((a, b) => a + b, 0)
  const head = (text: string, column: number, note = '') => (
    <button key={`${column}${text}`} role="columnheader" title={note || undefined} aria-sort={sort?.column === column ? (sort.down ? 'descending' : 'ascending') : undefined}
      className={column === -1 ? 'fixed' : undefined} onClick={() => setSort((now) => (now?.column !== column ? { column, down: false } : now.down ? null : { column, down: true }))}>
      <span className="name">{text}</span>{sort?.column === column && <span aria-hidden>{sort.down ? '↓' : '↑'}</span>}
    </button>
  )
  // An object has a page of its own. Only the number opens it, so that the text of a row can be selected
  const open = (index: number) => {
    const row = loaded.get(index)
    if (!row) return
    if (table.groups.length) go(href(route.project, route.variant, 'table', { id: table.id, q, row: row.p }))
    else change({ row: row.p })
  }
  const places = table.groups.map((group, i) => ({ group, columns: table.columns.filter((c) => c.group === i).length }))
  const module = data.modules.find((m) => m.name === table.module)
  return (
    <div className="table-view">
      <div className="table-head">
        <div className="line">
          <h1>{table.module === 'Overview' ? table.title : table.symbol}</h1>
          <span className="muted">{q ? `${number(total)} of ${plural(table.rows, 'row')}` : plural(table.rows, 'row')}</span>
        </div>
        <p className="muted small">
          {module && <><a href={href(route.project, route.variant, 'module', { id: module.name })}>{module.name}</a>{' · '}</>}
          {table.type && `${table.type} · `}
          {table.file ? <button className="link" title={table.file} onClick={() => show({ file: table.file, line: Math.max(1, table.line) })}>{fileName(table.file)}{table.line > 0 && `:${table.line}`}</button> : 'Each row is one object, with what all files say about it. Click its number to see where each value is from.'}
        </p>
        {table.kind === 'report' && <p className="warned small">This is a CSV report. It can be older than the code, so nothing else here uses its values.</p>}
        {table.problems.map((text) => <p key={text} className="warned small">Look at this: {text}.</p>)}
        <div className="tools">
          <SearchField value={q} onChange={(text) => change({ q: text, row: undefined })} label="Filter by name or value" />
          <a className="button" download title="These rows in this order, as an Excel file" href={tableAddress(path, { id: table.id, q, sort: sort?.column, down: sort?.down })}>{q ? 'Download these rows' : 'Download table'}</a>
        </div>
        <ErrorText error={error} />
      </div>
      <div className="table-body">
        <div className={`grid${table.groups.length ? ' objects' : ''}`} ref={scroller} role="table" aria-rowcount={total + 1} aria-label={table.symbol}>
          <div className="grid-top" style={{ width: full }}>
            {places.length > 0 && (
              <div className="grid-row grid-places" role="row" style={{ gridTemplateColumns: template }}>
                <span role="columnheader" className="index" />{named && <span role="columnheader" className="fixed" />}
                {places.map(({ group, columns }) => (
                  <span key={`${group.title} ${group.symbol}`} role="columnheader" style={{ gridColumn: `span ${columns}` }} title={`${group.title} ${group.symbol}${group.how && `, ${group.how}`}`}>
                    <span className="stays" style={{ left: 60 + (named ? nameWidth : 0) + 10 }}>{group.symbol ? <>{group.symbol} <span className="muted">{group.title}</span></> : group.title}</span>
                  </span>
                ))}
              </div>
            )}
            <div className="grid-row grid-head" role="row" style={{ gridTemplateColumns: template }}>
              <span role="columnheader" className="index">No.</span>
              {grouped && <span role="columnheader">Array</span>}
              {named && head('Name', -1)}
              {second && <span role="columnheader">Second name</span>}
              {table.columns.map((c, i) => head(c.name, i, c.note))}
            </div>
          </div>
          {found === 0 && <p className="empty">No row has this.</p>}
          <div style={{ height: virtual.getTotalSize(), width: full, minWidth: '100%', position: 'relative' }}>
            {items.map((item) => {
              const row = loaded.get(item.index)
              return (
                <div key={item.key} role="row" aria-rowindex={item.index + 2}
                  className={`grid-row${row?.k ? ' special' : ''}${row && row.p === chosen ? ' chosen' : ''}`}
                  style={{ gridTemplateColumns: template, transform: `translateY(${item.start}px)`, height: HEIGHT }}>
                  {row && (
                    <>
                      <span role="cell" className="index"><button className="link" title="Details" aria-label={`Details of row ${row.i}`} onClick={() => open(item.index)}>{row.i}</button></span>
                      {grouped && <span role="cell" title={row.a}>{row.a}</span>}
                      {named && <span role="cell" className="fixed" title={row.n}>{row.n || (row.k && <em className="muted">{row.k}</em>)}</span>}
                      {second && <span role="cell" title={row.m}>{row.m}</span>}
                      {table.columns.map((c, i) => <span role="cell" key={c.name}>{row.c[i] && <Value cell={row.c[i]} route={route} />}</span>)}
                    </>
                  )}
                </div>
              )
            })}
          </div>
        </div>
        {chosen !== null && <Details path={path} route={route} data={data} table={table} position={chosen} show={show}
          row={[...loaded.values()].find((r) => r.p === chosen)} onClose={() => change({ row: undefined })} />}
      </div>
    </div>
  )
}

function columnWidths(table: Table, rows: Row[]): number[] {
  return table.columns.map((column, i) => {
    const longest = rows.reduce((most, row) => {
      const cell = row.c[i]
      if (!cell) return most
      const { text, more } = shown(cell)
      return Math.max(most, text.length + Math.min(more.length, 14) + 1)
    }, 0)
    return Math.min(380, Math.max(64, column.name.length * 7 + 30, longest * 7 + 20))
  })
}

function Value({ cell, route }: { cell: Cell; route: Route }) {
  const { text, more } = shown(cell)
  const title = more ? `${text}  =  ${more}` : text
  return (
    <span className="value" title={title}>
      {cell.to ? <a href={tableHref(route, cell.to[0], cell.to[1])} draggable={false} onClick={(e) => { if (window.getSelection()?.toString()) e.preventDefault() }}>{text}</a> : text}
      {more && more.length <= 14 && <span className="muted"> {more}</span>}
    </span>
  )
}

/** One row with all its fields, for tables that are wider than the screen. */
function Details({ path, route, data, table, position, row, show, onClose }: Props & { position: number; row?: Row; onClose: () => void }) {
  // A row that is not loaded, because the filter hides it or it is far away
  const alone = useQuery({
    queryKey: [path, 'row', table.id, position],
    queryFn: () => call<Page<Row>>(`${path}/table${search({ id: table.id, offset: position, limit: 1 })}`),
    enabled: !row,
    staleTime: Infinity,
  })
  const found = row ?? alone.data?.rows[0]
  if (!found) return null
  return (
    <aside className="details" aria-label="Details of the row">
      <div className="line"><h2 className="wrap">{found.n || `Row ${found.i}`}</h2><span className="spacer" /><button className="quiet" onClick={onClose}>Close</button></div>
      <p className="muted small">
        No. {found.i}{found.k && ` · ${found.k}`}{found.a && ` · ${found.a}`}{found.m && ` · ${found.m}`}
        {found.l > 0 && table.file && <>{' · '}<button className="link" onClick={() => show({ file: table.file, line: found.l })}>Line {found.l}</button></>}
      </p>
      <dl>
        {table.columns.map((column, i) => {
          const cell = found.c[i]
          if (!cell) return null
          return (
            <div key={column.name}>
              <dt title={column.note || undefined}>{column.name}</dt>
              <dd><CellText cell={cell} route={route} data={data} /></dd>
            </div>
          )
        })}
      </dl>
      <Connections path={path} route={route} data={data} table={table} position={position} show={show} />
    </aside>
  )
}
