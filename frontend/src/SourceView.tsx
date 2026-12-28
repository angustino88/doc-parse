import { keepPreviousData, useQueries, useQuery } from '@tanstack/react-query'
import { useVirtualizer } from '@tanstack/react-virtual'
import { useEffect, useMemo, useRef, useState } from 'react'
import { call, type FileEntry, type Index, type Places, search, titleOfThings, type Window } from './api'
import { CodeText } from './Code'
import { Loading } from './Muncher'
import { go, href, type Route, tableHref } from './route'
import { ErrorText, fileName, number, plural, SearchField } from './ui'

const STEP = 500
const HEIGHT = 20

/** All files of the variant as they are, with a way from a line to the object that it is about. */
export function SourceView({ path, route, data }: { path: string; route: Route; data: Index }) {
  const files = useQuery({ queryKey: [path, 'files'], queryFn: () => call<FileEntry[]>(`${path}/files`), staleTime: Infinity })
  const [words, setWords] = useState('')
  const file = route.query.get('file') ?? ''
  const line = Number(route.query.get('line')) || undefined
  const to = (name: string, at?: number) => href(route.project, route.variant, 'source', { file: name, line: at })
  const text = words.trim()
  const lines = useQuery({
    queryKey: [path, 'find', text],
    queryFn: () => call<Places>(`${path}/find${search({ q: text })}`),
    enabled: text.length >= 2,
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  })
  const groups = useMemo(() => {
    const found = new Map<string, FileEntry[]>()
    for (const entry of files.data ?? []) {
      if (!text.toLowerCase().split(/\s+/).every((word) => entry.path.toLowerCase().includes(word))) continue
      const group = entry.module || 'Other files'
      found.set(group, [...(found.get(group) ?? []), entry])
    }
    return [...found].sort(([a], [b]) => Number(a === 'Other files') - Number(b === 'Other files') || a.localeCompare(b))
  }, [files.data, text])
  if (files.isPending) return <Loading text="Loading the source" />
  const chosen = files.data?.find((f) => f.path === file)
  return (
    <div className="split">
      <aside className="pane" aria-label="Files">
        <div className="pane-top"><SearchField value={words} onChange={setWords} label="Find a file or a text in all files" /></div>
        <div className="pane-list">
          <ErrorText error={files.error ?? lines.error} />
          {groups.map(([module, entries]) => (
            <section key={module}>
              <h3>{module}</h3>
              {entries.map((f) => <a key={f.path} className={`pane-link${f.path === file ? ' current' : ''}`} title={f.path} href={to(f.path)}><span className="name">{fileName(f.path)}</span></a>)}
            </section>
          ))}
          {text.length >= 2 && lines.isFetching && <Loading small text="Searching all files" />}
          {text.length >= 2 && lines.data && (
            <>
              <h3>{plural(lines.data.total, 'line')} with this text</h3>
              {lines.data.files.map((f) => (
                <section key={f.file}>
                  <p className="muted small name" title={f.file}>{fileName(f.file)} <span className="badge">{number(f.total ?? f.lines.length)}</span></p>
                  {f.lines.map((l) => <a key={l.line} className={`pane-link found mono${f.file === file && l.line === line ? ' current' : ''}`} title={l.text} href={to(f.file, l.line)}><span className="line-number">{l.line}</span><span className="name">{l.text}</span></a>)}
                </section>
              ))}
            </>
          )}
          {files.data && !groups.length && !lines.data?.total && !lines.isFetching && <p className="empty">Nothing has this.</p>}
        </div>
      </aside>
      {chosen ? <File key={`${path} ${file}`} path={path} route={route} data={data} entry={chosen} line={line} to={(at) => to(file, at)} />
        : <div className="center">{file && files.data ? <p>This file is not in this variant.</p> : <p className="muted">Choose a file, or search for a text in all {files.data ? number(files.data.length) : ''} files.</p>}</div>}
    </div>
  )
}

function File({ path, route, data, entry, line, to }: { path: string; route: Route; data: Index; entry: FileEntry; line?: number; to: (line: number) => string }) {
  const file = entry.path
  const scroller = useRef<HTMLDivElement>(null)
  const [total, setTotal] = useState<number | null>(null)
  const virtual = useVirtualizer({ count: total ?? 0, getScrollElement: () => scroller.current, estimateSize: () => HEIGHT, overscan: 20 })
  const items = virtual.getVirtualItems()
  const start = total === null ? Math.floor(((line ?? 1) - 1) / STEP) : Math.floor((items[0]?.index ?? 0) / STEP)
  const end = total === null ? start : Math.floor((items.at(-1)?.index ?? 0) / STEP)
  const numbers = Array.from({ length: end - start + 1 }, (_, i) => start + i)
  const { parts, error } = useQueries({
    queries: numbers.map((part) => ({
      queryKey: [path, 'lines', file, part],
      queryFn: () => call<Window>(`${path}/source${search({ file, line: part * STEP + 1, count: STEP })}`),
      staleTime: Infinity,
    })),
    combine: (results) => ({ parts: new Map(results.flatMap((r, i) => (r.data ? [[numbers[i]!, r.data] as const] : []))), error: results.find((r) => r.error)?.error }),
  })
  const known = [...parts.values()][0]?.total
  useEffect(() => { if (known !== undefined) setTotal(known) }, [known])
  // The width only grows, so that the page does not jump while it is scrolled
  const widest = useRef(80)
  for (const part of parts.values()) for (const text of part.lines) widest.current = Math.max(widest.current, text.length + 4)

  const [words, setWords] = useState('')
  const hits = useQuery({
    queryKey: [path, 'find', words, file],
    queryFn: () => call<Places>(`${path}/find${search({ q: words, file })}`),
    enabled: words.length >= 2,
    staleTime: Infinity,
  })
  const found = words.length >= 2 ? hits.data?.files[0]?.lines.map((l) => l.line) ?? [] : []
  const count = hits.data?.total ?? 0
  const at = line === undefined ? -1 : found.indexOf(line)
  const step = (by: 1 | -1) => {
    if (!found.length) return
    // From the chosen line on, and after the last one again the first one
    const later = found.findIndex((l) => l > (line ?? 0))
    const next = at >= 0 ? at + by : by > 0 ? Math.max(later, 0) : (later < 0 ? found.length : later) - 1
    go(to(found[(next + found.length) % found.length]!), true)
  }
  const went = useRef<string>('')
  useEffect(() => {
    if (total === null || line === undefined || went.current === String(line)) return
    went.current = String(line)
    virtual.scrollToIndex(line - 1, { align: 'center' })
  }, [total, line, virtual])

  // The lines are long, so the text can be far to the right
  const loaded = line !== undefined && parts.has(Math.floor((line - 1) / STEP))
  useEffect(() => {
    if (at < 0 || !loaded) return
    const frame = requestAnimationFrame(() => scroller.current?.querySelector('.here mark')?.scrollIntoView({ block: 'nearest', inline: 'center' }))
    return () => cancelAnimationFrame(frame)
  }, [at, line, loaded])

  const module = data.modules.find((m) => m.name === entry.module)
  const tables = data.tables.filter((t) => t.file === file)
  return (
    <section className="file" aria-label={fileName(file)}>
      <header className="file-head">
        <div className="tools">
          <h1 className="wrap">{fileName(file)}</h1>
          <span className="muted small">{total !== null && plural(total, 'line')}{module && <>{' · '}<a href={href(route.project, route.variant, 'module', { id: module.name })}>{module.name}</a></>}</span>
          <span className="spacer" />
          <form className="tools" onSubmit={(e) => { e.preventDefault(); step(1) }}>
            <SearchField value={words} onChange={setWords} label="Find in this file" />
            {words.length >= 2 && hits.isPending && <Loading small text="Searching" />}
            {words.length >= 2 && hits.data && <span className="muted small">{count === 0 ? 'Not there' : `${at >= 0 ? `${number(at + 1)} of ` : ''}${number(count)}${count > found.length ? ` (first ${number(found.length)})` : ''}`}</span>}
            <button type="button" aria-label="Line with this text before" disabled={!found.length} onClick={() => step(-1)}>↑</button>
            <button aria-label="Next line with this text" disabled={!found.length}>↓</button>
          </form>
        </div>
        <p className="muted small wrap">{file}</p>
        {tables.length > 0 && <p className="small wrap">Tables: {tables.slice(0, 12).map((t, i) => <span key={t.id}>{i > 0 && ', '}<a href={tableHref(route, t.id)}>{t.symbol}</a></span>)}{tables.length > 12 && ` and ${tables.length - 12} more`}</p>}
        <ErrorText error={error ?? hits.error} />
      </header>
      {total === null && !error && <Loading text={`Reading ${fileName(file)}`} />}
      <div className="file-code" hidden={total === null} ref={scroller} tabIndex={0} aria-label="Code">
        <div style={{ position: 'relative', height: virtual.getTotalSize(), minWidth: `calc(${widest.current}ch + 90px)` }}>
          {items.map((item) => {
            const part = parts.get(Math.floor(item.index / STEP))
            const no = item.index + 1
            const text = part?.lines[item.index % STEP] ?? ''
            const about = part?.about[no]
            const hit = words.length >= 2 ? text.toLowerCase().indexOf(words.toLowerCase()) : -1
            return (
              <div key={item.key} className={`code-line${no === line ? ' here' : ''}`} style={{ transform: `translateY(${item.start}px)`, height: HEIGHT }}>
                <a className="line-number" href={to(no)} onClick={(e) => { e.preventDefault(); went.current = String(no); go(to(no), true) }}>{no}</a>
                <span className="about">{about && <a href={tableHref(route, about[0]!.table, about[0]!.row)} title={titleOfThings(data, about)} aria-label={titleOfThings(data, about)}>↗</a>}</span>
                <CodeText text={text} file={file} parts={hit >= 0 ? [[hit, hit + words.length]] : null} />
              </div>
            )
          })}
        </div>
      </div>
    </section>
  )
}
