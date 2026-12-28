import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { type KeyboardEvent, useEffect, useMemo, useRef, useState } from 'react'
import { call, type FileEntry, type Found, type Index, type Macro, type Page, type Row, search, type Table } from './api'
import { titleOf } from './cells'
import { Loading } from './Muncher'
import { CellText, Top, Topics } from './ObjectView'
import { go, href, type Route, tableHref } from './route'
import { ownName, topicsOf } from './topics'
import { Breakable, ErrorText, fileName, number } from './ui'

interface Hit { key: string; group: string; name: string; about: string; to: string; table?: Table; row?: number; macro?: Macro }
interface Props { path: string; route: Route; data: Index; first: string; onClose: () => void }

/** Ctrl+K: look something up and see its values, without leaving the page. */
export function Quick({ path, route, data, first, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [text, setText] = useState(first)
  const [words, setWords] = useState(first.trim())
  const [at, setAt] = useState(0)
  useEffect(() => { dialog.current?.showModal(); return () => dialog.current?.close() }, [])
  useEffect(() => { const timer = setTimeout(() => { setWords(text.trim()); setAt(0) }, 150); return () => clearTimeout(timer) }, [text])
  useEffect(() => { addEventListener('hashchange', onClose); return () => removeEventListener('hashchange', onClose) }, [onClose])
  const found = useQuery({
    queryKey: [path, 'search', words],
    queryFn: () => call<Found>(`${path}/search${search({ q: words })}`),
    enabled: words.length >= 2, placeholderData: keepPreviousData, staleTime: Infinity,
  })
  const files = useQuery({ queryKey: [path, 'files'], queryFn: () => call<FileEntry[]>(`${path}/files`), staleTime: Infinity })
  const hits = useMemo((): Hit[] => {
    if (words.length < 2 || !found.data) return []
    const tables = new Map(data.tables.map((t) => [t.id, t]))
    const rows = found.data.rows.map((r): Hit => {
      const table = tables.get(r.table)
      return { key: `r ${r.table} ${r.row}`, group: table?.module === 'Overview' ? 'Objects' : 'Rows', name: r.name || `No. ${r.row}`, about: r.why ? `${titleOf(data, r.table)}, ${r.why}` : titleOf(data, r.table), to: tableHref(route, r.table, r.row), table, row: r.row }
    })
    const seen = new Set<string>()
    const unique = rows.filter((r) => !seen.has(r.key) && seen.add(r.key))
    return [
      ...unique.filter((r) => r.group === 'Objects').slice(0, 40),
      ...found.data.macros.map((m, i): Hit => ({ key: `m ${i} ${m.name}`, group: 'Defines', name: m.name, about: m.raw.slice(0, 80), to: href(route.project, route.variant, 'defines', { q: m.name }), macro: m })),
      ...found.data.tables.map((id): Hit => ({ key: `t ${id}`, group: 'Tables', name: titleOf(data, id), about: `${number(tables.get(id)?.rows ?? 0)} rows`, to: tableHref(route, id) })),
      ...(files.data ?? []).filter((f) => fileName(f.path).toLowerCase().includes(words.toLowerCase())).slice(0, 10).map((f): Hit => ({ key: `f ${f.path}`, group: 'Files', name: fileName(f.path), about: f.path, to: href(route.project, route.variant, 'source', { file: f.path }) })),
      ...unique.filter((r) => r.group === 'Rows').slice(0, 30),
    ]
  }, [found.data, files.data, words, data, route])
  const chosen = hits[Math.min(at, hits.length - 1)]
  useEffect(() => { list.current?.querySelector('[aria-selected=true]')?.scrollIntoView({ block: 'nearest' }) }, [at])
  const keys = (e: KeyboardEvent) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      setAt((now) => Math.max(0, Math.min(hits.length - 1, now + (e.key === 'ArrowDown' ? 1 : -1))))
    } else if (e.key === 'Enter' && chosen) { e.preventDefault(); go(chosen.to); onClose() }
  }
  return (
    <dialog ref={dialog} className="quick" aria-label="Quick check" onCancel={(e) => { e.preventDefault(); onClose() }} onMouseDown={(e) => { if (e.target === dialog.current) onClose() }}>
      <div className="quick-body">
        <input autoFocus type="search" role="combobox" aria-expanded={hits.length > 0} aria-controls="quick-list" aria-activedescendant={chosen ? 'quick-chosen' : undefined}
          aria-label="Quick check" placeholder="Name of an event, DTC, signal, define or file, or a number such as 0x511111" value={text} onChange={(e) => setText(e.target.value)} onFocus={(e) => e.target.select()} onKeyDown={keys} />
        <ErrorText error={found.error} />
        {words.length < 2 ? <p className="empty">Type at least two characters. A DTC code, an event ID or a CAN ID works too.</p> : found.isPending ? <Loading text="Searching" /> : found.data && !hits.length ? <p className="empty">Nothing has this name or number.</p> : (
          <div className="quick-parts">
            <div id="quick-list" ref={list} className="quick-list" role="listbox" aria-label="Found">
              {hits.map((h, i) => (
                <div key={h.key} role="presentation">
                  {h.group !== hits[i - 1]?.group && <h3>{h.group}</h3>}
                  <div role="option" id={h === chosen ? 'quick-chosen' : undefined} aria-selected={h === chosen} onClick={() => setAt(i)} onDoubleClick={() => { go(h.to); onClose() }}>
                    <span className="name">{h.name}</span><span className="muted small name">{h.about}</span>
                  </div>
                </div>
              ))}
            </div>
            <div className="quick-view">{chosen && <Preview key={chosen.key} hit={chosen} path={path} route={route} data={data} />}</div>
          </div>
        )}
        <p className="quick-keys muted small"><kbd>↑</kbd> <kbd>↓</kbd> choose <kbd>Enter</kbd> open the page <kbd>Esc</kbd> close</p>
      </div>
    </dialog>
  )
}

function Preview({ hit, path, route, data }: { hit: Hit; path: string; route: Route; data: Index }) {
  const { table, row, macro } = hit
  const found = useQuery({
    queryKey: [path, 'row', table?.id, row],
    queryFn: () => call<Page<Row>>(`${path}/table${search({ id: table!.id, offset: row, limit: 1 })}`),
    enabled: !!table && row !== undefined, staleTime: Infinity,
  })
  const own = found.data?.rows[0]
  const page = useMemo(() => own && table && topicsOf(table, own), [own, table])
  const open = (place: { file: string; line: number }) => go(href(route.project, route.variant, 'source', { file: place.file, line: place.line }))
  return (
    <>
      <div className="tools"><h2 className="wrap"><Breakable text={hit.name} /></h2><span className="spacer" /><a className="button" href={hit.to}>Open</a>
        {table && table.groups.length > 0 && <a className="button" href={href(route.project, route.variant, 'pair', { id: table.id, row })}>Compare with…</a>}</div>
      <p className="muted small wrap">{hit.about}</p>
      {macro && (
        <dl className="attributes">
          <div><dt>Value</dt><dd className="mono">{String(macro.value ?? macro.raw)}</dd></div>
          {macro.value !== undefined && String(macro.value) !== macro.raw && <div><dt>Written</dt><dd className="mono">{macro.raw}</dd></div>}
          {macro.comment && <div><dt>Comment</dt><dd>{macro.comment}</dd></div>}
          <div><dt>Module</dt><dd>{macro.module}</dd></div>
          <div><dt>File</dt><dd><button className="link" onClick={() => open(macro)}>{fileName(macro.file)}:{macro.line}</button></dd></div>
        </dl>
      )}
      <ErrorText error={found.error} />
      {found.isLoading && <Loading small text="Opening it" />}
      {own && table && (page ? <><Top facts={page.top} route={route} /><Topics topics={page.topics} route={route} data={data} show={open} /></> : (
        <dl className="attributes">
          {table.columns.map((column, i) => own.c[i] && (
            <div key={column.name}><dt><Breakable text={ownName(column.name, column.group === null ? '' : table.groups[column.group]?.symbol)} /></dt><dd><CellText brief cell={own.c[i]} route={route} data={data} /></dd></div>
          ))}
        </dl>
      ))}
    </>
  )
}
