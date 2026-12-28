import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { Fragment, type ReactNode, useState } from 'react'
import { type ChangedFile, type ChangedFiles, call, type DiffLine, type FileDiff, search, type Thing } from './api'
import { CodeText } from './Code'
import type { Sides } from './Compare'
import { changedParts, type Range } from './highlight'
import { Loading } from './Muncher'
import { type Reviews, Verdict } from './reviews'
import { go, href, tableHref } from './route'
import { type State, WORDS } from './said'
import { ErrorText, number, plural, SearchField, STATES } from './ui'

const WHOLE = 1_000_000
const entry = ({ id, print }: ChangedFile) => ({ subject: id, print })

/** Remembers how somebody likes to look at it. */
export function useChoice(key: string, first: boolean): [boolean, (value: boolean) => void] {
  const [value, set] = useState(() => (localStorage.getItem(key) ?? String(first)) === 'true')
  return [value, (next) => { set(next); localStorage.setItem(key, String(next)) }]
}

export const useFiles = ({ project, query }: Sides) => useQuery({
  queryKey: ['compare', project, query, 'files'],
  queryFn: () => call<ChangedFiles>(`/projects/${project}/compare/files${search(query)}`),
  enabled: !!query.b,
  staleTime: Infinity,
})

export function Files({ sides, reviews }: { sides: Sides; reviews: Reviews }) {
  const { route } = sides
  const found = useFiles(sides)
  const [code, setCode] = useChoice('diff-code', true)
  const [reports, setReports] = useChoice('diff-reports', false)
  const [words, setWords] = useState('')
  const state = (f: ChangedFile): State => reviews.of('files', entry(f))?.state ?? ''
  if (!found.data) return found.error ? <ErrorText error={found.error} /> : <Loading text="Comparing the files" />
  const size = (f: ChangedFile) => (code ? f.code : f.all)
  const known = found.data.files.filter((f) => reports || !f.report)
  const left = found.data.files.length - known.length
  const real = known.filter((f) => f.state !== 'changed' || size(f).added + size(f).removed > 0)
  const quiet = known.length - real.length
  const files = real.filter((f) => f.name.toLowerCase().includes(words.toLowerCase()))
  const chosen = files.find((f) => f.id === route.query.get('file')) ?? files[0]
  const to = (id: string) => sides.page({ tab: 'files', file: id })
  const reviewed = real.filter(state).length
  const next = chosen && files.slice(files.indexOf(chosen) + 1).find((f) => !state(f))
  return (
    <div className="review">
      <aside className="review-list" aria-label="Changed files">
        <SearchField value={words} onChange={setWords} label="Filter files" />
        <label className="check"><input type="checkbox" checked={code} onChange={(e) => setCode(e.target.checked)} />Ignore comments and spaces</label>
        <label className="check" title="They can be older than the code"><input type="checkbox" checked={!reports} onChange={(e) => setReports(!e.target.checked)} />Ignore CSV reports</label>
        <div>
          <p className="muted small">{number(reviewed)} of {plural(real.length, 'changed file')} reviewed{real.some((f) => state(f) === 'bad') && `, ${number(real.filter((f) => state(f) === 'bad').length)} not OK`}, {number(found.data.same)} the same</p>
          <progress value={reviewed} max={real.length || 1} />
        </div>
        <ul>
          {files.map((f) => (
            <li key={f.id} className={f === chosen ? 'current' : undefined}>
              <span className={`mark-${state(f) || 'open'}`} role="img" aria-label={WORDS[state(f)] || 'Open'} title={WORDS[state(f)] || 'Open'}>{{ ok: '✓', bad: '✗', '': '○' }[state(f)]}</span>
              <a href={to(f.id)} title={f.b ?? f.a ?? ''} aria-current={f === chosen || undefined}><span className="name">{f.name.slice(f.name.lastIndexOf('/') + 1)}</span></a>
              {f.state !== 'changed' && <span className={`chip ${f.state}`}>{STATES[f.state]}</span>}
              <Size {...size(f)} />
            </li>
          ))}
        </ul>
        {quiet > 0 && <p className="muted small">{plural(quiet, 'more file')} {quiet === 1 ? 'has' : 'have'} only changes in comments or spaces. <button className="link" onClick={() => setCode(false)}>Show</button></p>}
        {left > 0 && <p className="muted small">{plural(left, 'CSV report')} {left === 1 ? 'differs' : 'differ'} too. <button className="link" onClick={() => setReports(true)}>Show</button></p>}
      </aside>
      {chosen ? (
        <Diff key={`${chosen.id} ${code}`} sides={sides} file={chosen} code={code}
          review={<Verdict key={chosen.print} reviews={reviews} kind="files" entry={entry(chosen)} name={chosen.name} onOk={() => { if (next) go(to(next.id)) }} />} />
      ) : <p className="empty">{real.length ? 'No file has this in its name.' : quiet ? 'The code is the same. Only comments or spaces changed.' : left ? 'The code is the same. Only CSV reports differ.' : 'All files are the same.'}</p>}
    </div>
  )
}

const Size = ({ added, removed }: { added: number; removed: number }) => <span className="size"><span className="plus">+{number(added)}</span> <span className="minus">−{number(removed)}</span></span>

export const Layout = ({ split, onChange }: { split: boolean; onChange: (split: boolean) => void }) => (
  <div className="switch" role="group" aria-label="Layout">
    <button aria-pressed={!split} onClick={() => onChange(false)}>Unified</button>
    <button aria-pressed={split} onClick={() => onChange(true)}>Side by side</button>
  </div>
)

function Diff({ sides, file, code, review }: { sides: Sides; file: ChangedFile; code: boolean; review: ReactNode }) {
  const [split, setSplit] = useChoice('diff-split', false)
  const [whole, setWhole] = useState(false)
  const found = useInfiniteQuery({
    queryKey: ['compare', sides.project, sides.query, 'file', file.id, code, whole],
    queryFn: ({ pageParam }) => call<FileDiff>(`/projects/${sides.project}/compare/file${search({ ...sides.query, id: file.id, code, context: whole ? WHOLE : 3, start: pageParam })}`),
    initialPageParam: 0,
    getNextPageParam: (last) => last.next,
    staleTime: Infinity,
  })
  const pages = found.data?.pages ?? []
  const open = (side: 'a' | 'b') => { const r = side === 'a' ? sides.route : sides.other; return href(r.project, r.variant, 'source', { file: file[side]! }) }
  let last: DiffLine | undefined
  return (
    <section className="diff" aria-label={file.name}>
      <header className="diff-head">
        <div className="tools">
          <h3 className="wrap">{file.name}</h3>
          <Size {...(code ? file.code : file.all)} />
          <span className="spacer" />
          <Layout split={split} onChange={setSplit} />
          <label className="check"><input type="checkbox" checked={whole} onChange={(e) => setWhole(e.target.checked)} />Whole file</label>
        </div>
        <p className="small muted">Open {file.a && <a href={open('a')}>{sides.names[0]}</a>}{file.a && file.b && ' or '}{file.b && <a href={open('b')}>{sides.names[1]}</a>}</p>
        {review}
      </header>
      <ErrorText error={found.error} />
      {found.isPending && <Loading text={`Comparing ${file.name.slice(file.name.lastIndexOf('/') + 1)}`} />}
      <div className={`diff-code${split ? ' two' : ''}`}>
        {pages.map((page, p) => page.hunks.map((lines, h) => {
          const first = lines[0]!
          // A long change comes in parts, and between them nothing is left out
          const goesOn = last && ((first[1] !== null && first[1] === (last[1] ?? -1) + 1) || (first[2] !== null && first[2] === (last[2] ?? -1) + 1))
          last = lines.at(-1)
          return (
            <Fragment key={`${p} ${h}`}>
              {!goesOn && <div className="gap">Line {number(first[2] ?? first[1] ?? 1)}</div>}
              <Hunk lines={lines} page={page} file={file.name} split={split} sides={sides} />
            </Fragment>
          )
        }))}
      </div>
      {found.isFetchingNextPage ? <Loading small text="Comparing more of it" /> : found.hasNextPage && <p className="more"><button onClick={() => void found.fetchNextPage()}>Show more changes</button></p>}
    </section>
  )
}

type Shown = { line: DiffLine; parts?: Range[] | null }

/** Lines that were taken out, next to those that came in their place. */
function pairUp(lines: DiffLine[]): [Shown | null, Shown | null][] {
  const found: [Shown | null, Shown | null][] = []
  for (let i = 0; i < lines.length;) {
    if (lines[i]![0] === ' ') { const line = lines[i++]!; found.push([{ line }, { line }]); continue }
    const gone: DiffLine[] = [], come: DiffLine[] = []
    while (lines[i]?.[0] === '-') gone.push(lines[i++]!)
    while (lines[i]?.[0] === '+') come.push(lines[i++]!)
    for (let n = 0; n < Math.max(gone.length, come.length); n++) {
      const [a, b] = [gone[n], come[n]]
      const both = a && b
      found.push([a ? { line: a, parts: both && changedParts(a[3], b[3]) } : null, b ? { line: b, parts: both && changedParts(b[3], a[3]) } : null])
    }
  }
  return found
}

/** Without a page, the lines do not say what they are about. */
export function Hunk({ lines, page, file, split, sides }: { lines: DiffLine[]; page?: FileDiff; file: string; split: boolean; sides?: Sides }) {
  const pairs = pairUp(lines)
  const later = new Set(lines.flatMap((l) => (l[0] === '+' ? page?.about_b[l[2]!] ?? [] : [])).map((t) => `${t.table} ${t.name}`))
  const tags = ([sign, a, b]: DiffLine) => {
    const things = sign === '+' ? page?.about_b[b!] : sign === '-' ? page?.about_a[a!]?.filter((t) => !later.has(`${t.table} ${t.name}`)) : undefined
    return sides && things?.length ? <Tags things={things} sides={sides} old={sign === '-'} /> : null
  }
  const text = ({ line, parts }: Shown) => <CodeText text={line[3]} file={file} parts={parts} />
  const look = (line?: DiffLine) => (line?.[0] === '+' ? 'plus' : line?.[0] === '-' ? 'minus' : '')
  if (split) {
    return pairs.map(([a, b], i) => (
      <div key={i} className="diff-row">
        <span className={`no ${look(a?.line)}`}>{a?.line[1]}</span><span className={`text ${a ? look(a.line) : 'none'}`}>{a && a.line[1] !== null && <>{text(a)}{tags(a.line)}</>}</span>
        <span className={`no ${look(b?.line)}`}>{b?.line[2]}</span><span className={`text ${b ? look(b.line) : 'none'}`}>{b && b.line[2] !== null && <>{text(b)}{tags(b.line)}</>}</span>
      </div>
    ))
  }
  // First all that went, then all that came, as they are in the file
  const rows: Shown[] = []
  let come: Shown[] = []
  for (const [a, b] of pairs) {
    if (a?.line[0] === ' ') { rows.push(...come, a); come = [] } else { if (a) rows.push(a); if (b) come.push(b) }
  }
  rows.push(...come)
  return rows.map((row, i) => (
    <div key={i} className="diff-row">
      <span className={`no ${look(row.line)}`}>{row.line[1]}</span><span className={`no ${look(row.line)}`}>{row.line[2]}</span>
      <span className={`text ${look(row.line)}`}><span className="sign" aria-label={row.line[0] === '+' ? 'added' : row.line[0] === '-' ? 'removed' : undefined}>{row.line[0]}</span>{text(row)}{tags(row.line)}</span>
    </div>
  ))
}

/** What a changed line is about, so that nobody has to count the rows of an array. */
function Tags({ things, sides, old }: { things: Thing[]; sides: Sides; old: boolean }) {
  return <span className="tags">{things.slice(0, 3).map((t) => <a key={`${t.table} ${t.row}`} href={tableHref(old ? sides.route : sides.other, t.table, t.row)}>{t.name}</a>)}{things.length > 3 && <span className="muted">+{things.length - 3}</span>}</span>
}
