import { useQueries, useQuery } from '@tanstack/react-query'
import { useVirtualizer } from '@tanstack/react-virtual'
import { type CSSProperties, type KeyboardEvent, type PointerEvent, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { type Cell, call, type Index, type Page, type Row, search, type Table, tableAddress } from './api'
import { shown } from './cells'
import { Loading } from './Muncher'
import { CellText, Connections } from './ObjectView'
import { go, href, type Route, tableHref } from './route'
import { ErrorText, fileName, number, plural, SearchField, TextLink } from './ui'
import { Whole, type WholeCell } from './Whole'
import { limited, readWidths, tooLong, type Widths } from './widths'

const STEP = 200
const HEIGHT = 27
const NUMBER = 60 // width of the column with the number, which stays as it is
const PADDING = 20 // left and right of a text together
const BUTTON = 30 // the button that shows all of a cell
const HIDDEN = 14 // a longer meaning of a value is not in the row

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
  const auto = useMemo(() => columnWidths(table, sample), [table, sample])
  const nameWidth = Math.min(420, sample.reduce((most, r) => Math.max(most, Math.max(r.n.length, r.m?.length ?? 0) * 7 + 24), 140))
  const columns = [
    ...(grouped ? [{ key: 'array', text: 'Array', width: 260 }] : []),
    ...(named ? [{ key: 'name', text: 'Name', width: nameWidth, sort: -1 }] : []),
    ...(second ? [{ key: 'second', text: 'Second name', width: nameWidth }] : []),
    ...table.columns.map((c, i) => ({ key: `.${c.name}`, text: c.name, width: auto[i]!, sort: i, note: c.note })),
  ]

  // The widths that somebody chose stay, also in other projects. All others fit to what is in the column
  const store = `columns ${table.id}`
  const [own, setOwn] = useState(() => readWidths(localStorage.getItem(store)))
  const keep = (next: Widths) => {
    setOwn(next)
    if (Object.keys(next).length) localStorage.setItem(store, JSON.stringify(next))
    else localStorage.removeItem(store)
  }
  const widthOf = (key: string) => own[key] ?? columns.find((c) => c.key === key)?.width ?? 0
  const layout = (widths: Widths) => {
    const all = columns.map((c) => widths[c.key] ?? c.width)
    return {
      '--columns': [NUMBER, ...all].map((w) => `${w}px`).join(' '),
      '--full': `${all.reduce((a, b) => a + b, NUMBER)}px`,
      '--stays': `${NUMBER + (named ? widths.name ?? nameWidth : 0) + 10}px`,
    }
  }
  // While the mouse moves, only the style changes: a table can have thousands of cells in sight
  const preview = (key: string, width: number) => {
    for (const [name, value] of Object.entries(layout({ ...own, [key]: width }))) scroller.current?.style.setProperty(name, value)
  }
  const fit = (key: string) => {
    const at = columns.findIndex((c) => c.key === key) + 1
    let most = 0
    for (const row of scroller.current?.querySelectorAll('.grid-row:not(.grid-places)') ?? []) {
      let width = PADDING + 4
      for (const part of row.children[at]?.querySelectorAll('.value, .all, .name') ?? []) width += part.scrollWidth + (part.matches('.value') ? 0 : 8)
      most = Math.max(most, width)
    }
    if (most) keep({ ...own, [key]: limited(Math.min(most, 1600)) })
  }
  const head = ({ key, text, sort: column, note }: { key: string; text: string; sort?: number; note?: string }) => {
    const sorted = column !== undefined && sort?.column === column
    return (
      <span key={key} role="columnheader" title={note || undefined} aria-sort={sorted ? (sort.down ? 'descending' : 'ascending') : undefined} className={key === 'name' ? 'fixed' : undefined}>
        {column === undefined ? <span className="name">{text}</span> : (
          <button onClick={() => setSort((now) => (now?.column !== column ? { column, down: false } : now.down ? null : { column, down: true }))}>
            <span className="name">{text}</span>{sorted && <span aria-hidden>{sort.down ? '↓' : '↑'}</span>}
          </button>
        )}
        <Handle label={text} width={widthOf(key)} onMove={(width) => preview(key, width)} onDone={(width) => keep({ ...own, [key]: width })} onFit={() => fit(key)} />
      </span>
    )
  }

  const [whole, setWhole] = useState<WholeCell | null>(null)
  const closeWhole = useCallback(() => setWhole(null), [])
  const showWhole = (row: Row, column: string, lines: WholeCell['lines']) => (anchor: HTMLElement) =>
    setWhole((now) => (now?.anchor === anchor ? null : { anchor, column, row: row.n || `No. ${row.i}`, lines }))
  const plain = (row: Row, column: string, key: string, text = '') => (
    <Clipped title={text} cut={tooLong(text, widthOf(key) - PADDING)} onAll={showWhole(row, column, [{ text }])}>{text}</Clipped>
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
          {Object.keys(own).length > 0 && <button className="quiet" onClick={() => keep({})}>Reset column widths</button>}
        </div>
        <ErrorText error={error} />
      </div>
      <div className="table-body">
        <div className={`grid${table.groups.length ? ' objects' : ''}`} ref={scroller} style={layout(own) as CSSProperties} role="table" aria-rowcount={total + 1} aria-label={table.symbol}>
          <div className="grid-top">
            {places.length > 0 && (
              <div className="grid-row grid-places" role="row">
                <span role="columnheader" className="index" />{named && <span role="columnheader" className="fixed" />}
                {places.map(({ group, columns }) => (
                  <span key={`${group.title} ${group.symbol}`} role="columnheader" style={{ gridColumn: `span ${columns}` }} title={`${group.title} ${group.symbol}${group.how && `, ${group.how}`}`}>
                    <span className="stays">{group.symbol ? <>{group.symbol} <span className="muted">{group.title}</span></> : group.title}</span>
                  </span>
                ))}
              </div>
            )}
            <div className="grid-row grid-head" role="row">
              <span role="columnheader" className="index">No.</span>
              {columns.map(head)}
            </div>
          </div>
          {found === 0 && <p className="empty">No row has this.</p>}
          <div className="grid-rows" style={{ height: virtual.getTotalSize() }}>
            {items.map((item) => {
              const row = loaded.get(item.index)
              return (
                <div key={item.key} role="row" aria-rowindex={item.index + 2}
                  className={`grid-row${row?.k ? ' special' : ''}${row && row.p === chosen ? ' chosen' : ''}`}
                  style={{ transform: `translateY(${item.start}px)`, height: HEIGHT }}>
                  {row && (
                    <>
                      <span role="cell" className="index"><button className="link" title="Details" aria-label={`Details of row ${row.i}`} onClick={() => open(item.index)}>{row.i}</button></span>
                      {grouped && <span role="cell">{plain(row, 'Array', 'array', row.a)}</span>}
                      {named && <span role="cell" className="fixed">{row.n ? plain(row, 'Name', 'name', row.n) : row.k && <em className="muted">{row.k}</em>}</span>}
                      {second && <span role="cell">{plain(row, 'Second name', 'second', row.m)}</span>}
                      {table.columns.map((c, i) => {
                        const cell = row.c[i]
                        return <span role="cell" key={c.name}>{cell && <Value cell={cell} route={route} width={widthOf(`.${c.name}`)} onAll={(lines) => showWhole(row, c.name, lines)} />}</span>
                      })}
                    </>
                  )}
                </div>
              )
            })}
          </div>
        </div>
        {items.length > 0 && !error && !items.some((item) => loaded.has(item.index)) && <div className="over-grid"><Loading text="Loading the rows" /></div>}
        {chosen !== null && <Details path={path} route={route} data={data} table={table} position={chosen} show={show}
          row={[...loaded.values()].find((r) => r.p === chosen)} onClose={() => change({ row: undefined })} />}
      </div>
      {whole && <Whole cell={whole} onClose={closeWhole} />}
    </div>
  )
}

function columnWidths(table: Table, rows: Row[]): number[] {
  return table.columns.map((column, i) => {
    const longest = rows.reduce((most, row) => {
      const cell = row.c[i]
      if (!cell) return most
      const { text, more } = shown(cell)
      const button = several(cell) || more.length > HIDDEN ? BUTTON : 0
      return Math.max(most, (text.length + Math.min(more.length, HIDDEN) + 1) * 7 + button)
    }, 0)
    return Math.min(380, Math.max(64, column.name.length * 7 + 30, longest + PADDING))
  })
}

const several = (cell: Cell) => (cell.links?.length ?? 0) > 1

function Value({ cell, route, width, onAll }: { cell: Cell; route: Route; width: number; onAll: (lines: WholeCell['lines']) => (anchor: HTMLElement) => void }) {
  const { text, more } = shown(cell)
  const to = cell.to && tableHref(route, cell.to[0], cell.to[1])
  const list = several(cell) ? cell.links! : null
  const cut = !!list || more.length > HIDDEN || tooLong(more ? `${text} ${more}` : text, width - PADDING)
  const lines = () => list?.map(([name, table, row]) => ({ text: name, to: table ? tableHref(route, table, row) : undefined })) ?? [{ text, to }, ...(more ? [{ text: more }] : [])]
  return (
    <Clipped title={more ? `${text}  =  ${more}` : text} cut={cut} count={list?.length} onAll={(anchor) => onAll(lines())(anchor)}>
      {to ? <TextLink to={to}>{text}</TextLink> : text}
      {more && more.length <= HIDDEN && <span className="muted"> {more}</span>}
    </Clipped>
  )
}

/** The text of a cell. If it is cut off or a list, a button shows all of it. */
function Clipped({ title, cut, count, onAll, children }: { title: string; cut: boolean; count?: number; onAll: (anchor: HTMLElement) => void; children: ReactNode }) {
  return (
    <>
      <span className="value" title={title}>{children}</span>
      {cut && <button className="all" aria-haspopup="dialog" aria-label={count ? `Show all ${count}` : 'Show all of it'} title="Show all, to read and copy" onClick={(e) => onAll(e.currentTarget)}>{count ? number(count) : '…'}</button>}
    </>
  )
}

/** The right edge of a column. Drag it, or use the arrow keys. A double click or Enter makes the column as wide as its text. */
function Handle({ label, width, onMove, onDone, onFit }: { label: string; width: number; onMove: (width: number) => void; onDone: (width: number) => void; onFit: () => void }) {
  const start = useRef<{ x: number; width: number; now: number } | null>(null)
  const move = (e: PointerEvent) => {
    if (!start.current) return
    start.current.now = limited(start.current.width + e.clientX - start.current.x)
    onMove(start.current.now)
  }
  const end = () => {
    const last = start.current
    start.current = null
    if (last && last.now !== last.width) onDone(last.now)
  }
  const cancel = () => { if (start.current) onMove(start.current.width); start.current = null }
  const keys = (e: KeyboardEvent) => {
    const by = { ArrowLeft: -10, ArrowRight: 10 }[e.key]
    if (by) { e.preventDefault(); onDone(limited(width + by)) } else if (e.key === 'Enter') { e.preventDefault(); onFit() }
  }
  return (
    <span className="handle" role="separator" aria-orientation="vertical" aria-label={`Width of ${label}`} aria-valuenow={width} tabIndex={0} title="Drag to change the width. Double-click to fit it to the text"
      onPointerDown={(e) => { if (e.button) return; e.currentTarget.setPointerCapture(e.pointerId); start.current = { x: e.clientX, width, now: width } }}
      onPointerMove={move} onPointerUp={end} onPointerCancel={cancel} onDoubleClick={onFit} onKeyDown={keys} />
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
  if (!found) return alone.isPending ? <aside className="details"><Loading small text="Opening the row" /></aside> : null
  return (
    <aside className="details" aria-label="Details of the row">
      <div className="line"><h2 className="wrap">{found.n || `Row ${found.i}`}</h2><span className="spacer" /><a className="button" href={href(route.project, route.variant, 'graph', { id: table.id, row: position })}>Graph</a><button className="quiet" onClick={onClose}>Close</button></div>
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
