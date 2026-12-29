import { keepPreviousData, useQueries } from '@tanstack/react-query'
import { useVirtualizer } from '@tanstack/react-virtual'
import { type CSSProperties, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { call, search } from './api'
import type { Hub } from './Arxml'
import { type ArxmlColumn, type ArxmlKind, type ArxmlRow, arxmlAddress, arxmlPath, type Rows, shownValue } from './arxml'
import { ArxmlDetails } from './ArxmlDetails'
import { CopyDialog, DeleteDialog, NewDialog, SetDialog } from './ArxmlDialogs'
import { type Cell, ValueEditor } from './ArxmlEditor'
import { SheetDialog } from './ArxmlSheet'
import { Loading } from './Muncher'
import { go, type Route } from './route'
import { ErrorText, fileName, number, plural, Popup, SearchField } from './ui'

const STEP = 200
const HEIGHT = 27
const TICK = 40

const idOf = (row: ArxmlRow) => `${row.file} ${row.number}`

/** All containers of one kind, one in each row, to change in place. */
export function ArxmlTable({ hub, route, kind }: { hub: Hub; route: Route; kind: ArxmlKind }) {
  const { project, scope, edit, key, link } = hub
  const q = route.query.get('q') ?? ''
  const under = route.query.get('under') ?? ''
  const only = route.query.get('only') === '1'
  const at = route.query.get('at')
  const place = route.query.get('file') ?? ''
  const change = (values: Record<string, string | undefined>) =>
    go(link('table', { kind: kind.kind, q, under, only: only ? '1' : undefined, at: at ?? undefined, file: place, ...values }), true)

  const scroller = useRef<HTMLDivElement>(null)
  const [total, setTotal] = useState(kind.count)
  const virtual = useVirtualizer({ count: total, getScrollElement: () => scroller.current, estimateSize: () => HEIGHT, overscan: 12 })
  const items = virtual.getVirtualItems()
  const first = Math.floor((items[0]?.index ?? 0) / STEP), last = Math.floor((items.at(-1)?.index ?? 0) / STEP)
  const pages = Array.from({ length: last - first + 1 }, (_, i) => first + i)
  const { loaded, data, error } = useQueries({
    queries: pages.map((page) => ({
      queryKey: [...key, 'rows', kind.kind, q, under, only, page],
      queryFn: () => call<Rows>(`${arxmlPath(project.id)}/rows${search({ kind: kind.kind, scope, q, under, changed: only, offset: page * STEP, limit: STEP })}`),
      placeholderData: keepPreviousData,
    })),
    combine: (results) => {
      const loaded = new Map<number, ArxmlRow>()
      results.forEach((result, i) => { if (!result.isPlaceholderData) result.data?.rows.forEach((row, j) => loaded.set(pages[i]! * STEP + j, row)) })
      return { loaded, data: results.find((r) => r.data)?.data, error: results.find((r) => r.error)?.error }
    },
  })
  useEffect(() => { if (data) setTotal(data.total) }, [data])
  useEffect(() => { scroller.current?.scrollTo({ top: 0 }) }, [q, under, only])

  const [every, setEvery] = useState(false)
  const possible = data?.columns ?? []
  const unused = possible.filter((c) => !c.used).length
  const columns = useMemo(() => possible.filter((c) => c.used || every), [possible, every])
  const files = hub.data.files.filter((f) => f.configuration && (!scope || f.path.startsWith(`${scope}/`))).length
  // From the first rows, and then the same, so that nothing moves while somebody scrolls or changes a value
  const [sample, setSample] = useState<ArxmlRow[]>([])
  useEffect(() => { if (!sample.length && loaded.size) setSample([...loaded.values()]) }, [sample, loaded])
  const widths = useMemo(() => columns.map((c) => {
    const longest = sample.reduce((most, row) => Math.max(most, shownValue(c, row.values[c.name]).length), 0)
    return Math.min(300, Math.max(70, c.name.length * 7 + 24, longest * 7.5 + 24))
  }), [columns, sample])
  const nameWidth = Math.min(420, sample.reduce((most, r) => Math.max(most, r.name.length * 7.5 + 30), 160))
  const all = [TICK, nameWidth, ...widths, ...(files > 1 ? [220] : [])]
  const layout = { '--columns': all.map((w) => `${w}px`).join(' '), '--full': `${all.reduce((a, b) => a + b, 0)}px` } as CSSProperties

  const [chosen, setChosen] = useState<Map<string, ArxmlRow>>(new Map())
  const print = hub.data.print
  useEffect(() => { setChosen(new Map()) }, [print, q, under, only]) // the numbers of the rows can be other ones now
  const tick = (row: ArxmlRow) => setChosen((now) => { const next = new Map(now); if (!next.delete(idOf(row))) next.set(idOf(row), row); return next })
  const [cell, setCell] = useState<Cell | null>(null)
  const closeCell = useCallback(() => setCell(null), [])
  const [dialog, setDialog] = useState<'' | 'new' | 'copy' | 'delete' | 'set' | 'sheet'>('')
  const [rows, setRows] = useState<ArxmlRow[]>([]) // of the dialog: they stay when its change takes the ticks away
  const ask = (what: 'copy' | 'delete' | 'set') => { setRows([...chosen.values()]); setDialog(what) }
  const [menu, setMenu] = useState(false)
  const close = () => setDialog('')
  const everything = loaded.size > 0 && loaded.size === total && chosen.size === total

  return (
    <div className="table-view">
      <div className="table-head">
        <div className="line">
          <h1>{kind.name}</h1>
          <span className="muted">{q || under || only ? `${number(total)} of ${number(kind.count)}` : plural(kind.count, 'container')}</span>
        </div>
        <p className="muted small">{kind.kind}{under && <> · in {under} <button className="link" onClick={() => change({ under: undefined })}>Show all</button></>}</p>
        <div className="tools">
          <SearchField value={q} onChange={(text) => change({ q: text })} label="Filter by name or value" />
          <label className="check"><input type="checkbox" checked={only} onChange={(e) => change({ only: e.target.checked ? '1' : undefined })} />Only changed ones</label>
          {unused > 0 && <label className="check" title="Those that AUTOSAR has too. Nothing in these files has them yet, so look if your build tool knows them."><input type="checkbox" checked={every} onChange={(e) => setEvery(e.target.checked)} />Also {plural(unused, 'attribute')} not used yet</label>}
          {edit && kind.parent && <button onClick={() => setDialog('new')}>New</button>}
          <Popup open={menu} onClose={() => setMenu(false)} button={<button aria-expanded={menu} onClick={() => setMenu(!menu)}>Excel and CSV</button>}>
            <div className="space-menu" onClick={() => setMenu(false)}>
              <a download href={arxmlAddress(project.id, 'sheet', { kind: kind.kind, scope, all: every || undefined })}>Download this table as Excel</a>
              <a download href={arxmlAddress(project.id, 'sheet', { kind: kind.kind, scope, module: true, all: every || undefined })}>Download all of {kind.module} as Excel</a>
              <a download href={arxmlAddress(project.id, 'sheet', { kind: kind.kind, scope, format: 'csv', all: every || undefined })}>Download this table as CSV</a>
              {edit && <button onClick={() => setDialog('sheet')}>Load a changed file…</button>}
            </div>
          </Popup>
          {chosen.size > 0 && (
            <span className="chosen-tools"><strong>{number(chosen.size)} chosen:</strong>
              <button onClick={() => ask('set')}>Set a value</button>
              {chosen.size === 1 && kind.parent && <button onClick={() => ask('copy')}>Copy</button>}
              {kind.parent && <button onClick={() => ask('delete')}>Delete</button>}
            </span>
          )}
        </div>
        <ErrorText error={error} />
      </div>
      <div className="table-body">
        <div className="grid arxml-grid objects" ref={scroller} style={layout} role="table" aria-rowcount={total + 1} aria-label={kind.name}>
          <div className="grid-top">
            <div className="grid-row grid-head" role="row">
              <span role="columnheader" className="index tick">{edit && <input type="checkbox" aria-label="Choose all rows in sight" checked={everything}
                onChange={() => setChosen(everything ? new Map() : new Map([...loaded.values()].map((r) => [idOf(r), r])))} />}</span>
              <span role="columnheader" className="fixed"><span className="name">Name</span></span>
              {columns.map((c) => <span key={c.name} role="columnheader" className={c.used ? undefined : 'muted'} title={`${c.name}${c.type ? `, ${c.type.replace(/^ECUC-|-(PARAM-)?DEF$/g, '').toLowerCase()}` : ''}`}><span className="name">{c.name}</span></span>)}
              {files > 1 && <span role="columnheader"><span className="name">File</span></span>}
            </div>
          </div>
          {data && total === 0 && <p className="empty">{only ? 'None of them was changed here.' : 'No container has this.'}</p>}
          <div className="grid-rows" style={{ height: virtual.getTotalSize() }}>
            {items.map((item) => {
              const row = loaded.get(item.index)
              return (
                <div key={item.key} role="row" aria-rowindex={item.index + 2} style={{ transform: `translateY(${item.start}px)`, height: HEIGHT }}
                  className={`grid-row${row && row.path === at && (!place || place === row.file) ? ' chosen' : ''}`}>
                  {row && (
                    <>
                      <span role="cell" className="index tick">{edit && <input type="checkbox" aria-label={`Choose ${row.name}`} checked={chosen.has(idOf(row))} onChange={() => tick(row)} />}</span>
                      <span role="cell" className="fixed">
                        <button className="link value" title={row.path} onClick={() => change({ at: row.path, file: row.file })}>{row.name}</button>
                        {row.state === 'new' && <span className="chip new">New</span>}
                      </span>
                      {columns.map((c) => <Value key={c.name} row={row} column={c} onOpen={(anchor) => setCell((now) => (now?.anchor === anchor ? null : { anchor, row, column: c }))} />)}
                      {files > 1 && <span role="cell" title={row.file}><span className="value muted">{fileName(row.file)}</span></span>}
                    </>
                  )}
                </div>
              )
            })}
          </div>
        </div>
        {!data && !error && <div className="over-grid"><Loading text="Loading the containers" /></div>}
        {at !== null && <ArxmlDetails key={`${at} ${place}`} hub={hub} path={at} file={place} onClose={() => change({ at: undefined, file: undefined })} />}
      </div>
      {cell && <ValueEditor key={`${idOf(cell.row)} ${cell.column.name}`} hub={hub} cell={cell} onClose={closeCell} />}
      {dialog === 'set' && <SetDialog hub={hub} rows={rows} columns={possible} onClose={close} />}
      {dialog === 'copy' && rows[0] && <CopyDialog hub={hub} row={rows[0]} action="copy" onClose={close} />}
      {dialog === 'delete' && <DeleteDialog hub={hub} rows={rows} onClose={close} />}
      {dialog === 'new' && <NewDialog hub={hub} kind={kind.kind} parentKind={kind.parent} onClose={close} />}
      {dialog === 'sheet' && <SheetDialog hub={hub} kind={kind} onClose={close} />}
    </div>
  )
}

function Value({ row, column, onOpen }: { row: ArxmlRow; column: ArxmlColumn; onOpen: (anchor: HTMLElement) => void }) {
  const values = row.values[column.name]
  const text = shownValue(column, values)
  const changed = row.changed.includes(column.name)
  return (
    <span role="cell" className={changed ? 'edited' : undefined}>
      <button className="cell" title={values?.join('\n')} aria-label={`${column.name} of ${row.name}: ${text || (values ? 'empty' : 'not set')}${changed ? ', changed' : ''}`} onClick={(e) => onOpen(e.currentTarget)}>
        {values && values.length > 1 && <span className="badge">{values.length}</span>}
        <span className="value">{text || (values ? <span className="muted">(empty)</span> : '')}</span>
      </button>
    </span>
  )
}
