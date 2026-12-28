import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { call, type Index, type Macro, type Page, search } from './api'
import { Loading } from './Muncher'
import { go, href, type Route } from './route'
import { ErrorText, fileName, number, SearchField } from './ui'

const KINDS = { switch: 'Switches', value: 'Values', id: 'Names of numbers', table: 'Tables', function: 'With arguments', empty: 'Without a value' }
const STEP = 200

export function Defines({ path, route, data, show }: { path: string; route: Route; data: Index; show: (place: { file: string; line: number }) => void }) {
  const [module, kind, q] = ['module', 'kind', 'q'].map((key) => route.query.get(key) ?? '') as [string, string, string]
  const [page, setPage] = useState({ of: '', offset: 0 })
  const of = `${module} ${kind} ${q}`
  const offset = page.of === of ? page.offset : 0 // another filter starts at the beginning
  const change = (values: Record<string, string>) => go(href(route.project, route.variant, 'defines', { module, kind, q, ...values }), true)
  const found = useQuery({
    queryKey: [path, 'macros', of, offset],
    queryFn: () => call<Page<Macro>>(`${path}/macros${search({ module, kind, q, offset, limit: STEP })}`),
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  })
  const total = found.data?.total ?? 0
  return (
    <div className="page">
      <h1>Defines</h1>
      <div className="tools">
        <SearchField value={q} onChange={(text) => change({ q: text })} label="Filter by name or value" />
        <select aria-label="Module" value={module} onChange={(e) => change({ module: e.target.value })}>
          <option value="">All modules</option>
          {data.modules.filter((m) => m.configured).map((m) => <option key={m.name}>{m.name}</option>)}
        </select>
        <select aria-label="Kind" value={kind} onChange={(e) => change({ kind: e.target.value })}>
          <option value="">All kinds</option>
          {Object.entries(KINDS).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
        </select>
        <span className="spacer" />
        {total > STEP && (
          <>
            <button disabled={!offset} onClick={() => setPage({ of, offset: offset - STEP })}>Back</button>
            <button disabled={offset + STEP >= total} onClick={() => setPage({ of, offset: offset + STEP })}>Next</button>
          </>
        )}
        <span className="muted">{total > STEP ? `${number(offset + 1)} to ${number(Math.min(total, offset + STEP))} of ${number(total)}` : number(total)}</span>
      </div>
      <ErrorText error={found.error} />
      {found.isPending && <Loading text="Loading the defines" />}
      <table className="plain" hidden={!found.data}>
        <thead><tr><th>Module</th><th>Name</th><th>Value</th><th>Written</th><th>Comment</th><th>File</th></tr></thead>
        <tbody>{found.data?.rows.map((m, i) => (
          <tr key={i}>
            <td>{m.module}</td><td className="mono">{m.name}</td>
            <td className="mono">{m.value === undefined || String(m.value) === m.raw ? '' : String(m.value)}</td>
            <td className="mono written">{m.raw}</td><td className="muted">{m.comment}</td>
            <td><button className="link" title={m.file} onClick={() => show({ file: m.file, line: m.line })}>{fileName(m.file)}:{m.line}</button></td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  )
}
