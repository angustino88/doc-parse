import { useQuery, useQueryClient } from '@tanstack/react-query'
import { type ReactNode, useCallback, useEffect, useMemo, useState } from 'react'
import { call, type Project } from './api'
import { type ArxmlKind, arxmlPath, foldersOf, type ListName, type Overview, shownNumber } from './arxml'
import { ArxmlChanges } from './ArxmlChanges'
import { ArxmlList, LISTS } from './ArxmlList'
import { ArxmlNetwork } from './ArxmlNetwork'
import { useWriter } from './ArxmlSave'
import { ArxmlTable } from './ArxmlTable'
import { Loading } from './Muncher'
import { ARXML, go, href, type Route } from './route'
import { ErrorText, fileName, number, plural } from './ui'

/** What all parts of this page need. `link` keeps the folder that was chosen. */
export interface Hub {
  project: Project; data: Overview; scope: string; edit: boolean
  key: unknown[]; changed: () => Promise<void>
  link: (view: string, query?: Record<string, string | number | undefined>) => string
}

export function ArxmlPage({ route, project }: { route: Route; project: Project }) {
  const client = useQueryClient()
  const scope = route.query.get('in') ?? ''
  // Each refresh makes a new version, and all of it can be different then
  const key = useMemo(() => ['arxml', project.id, project.number ?? 1, scope], [project.id, project.number, scope])
  const overview = useQuery({
    queryKey: [...key, 'overview'],
    queryFn: () => call<Overview>(`${arxmlPath(project.id)}?${new URLSearchParams({ scope })}`),
    placeholderData: (before) => before,
  })
  const changed = useCallback(() => client.invalidateQueries({ queryKey: ['arxml', project.id] }), [client, project.id])
  if (overview.error) return <main className="center"><ErrorText error={overview.error} /></main>
  if (!overview.data) return <Loading text="Reading the ARXML files" />
  const hub: Hub = {
    project, data: overview.data, scope, key, changed, edit: project.role !== 'view' && !project.of,
    link: (view, query = {}) => href(project.id, ARXML, view, { in: scope, ...query }),
  }
  const kind = overview.data.kinds.find((k) => k.kind === route.query.get('kind'))
  return (
    <div className="variant">
      <Side hub={hub} route={route} />
      <main className="content">
        {route.view === 'table' ? (kind ? <ArxmlTable key={kind.kind} hub={hub} route={route} kind={kind} /> : <p className="empty">There are no such containers in these files.</p>)
          : route.view === 'changes' ? <ArxmlChanges hub={hub} />
          : route.view === 'network' ? <ArxmlNetwork hub={hub} />
          : Object.hasOwn(LISTS, route.view) ? <ArxmlList key={route.view} hub={hub} list={route.view as ListName} />
          : <Home hub={hub} />}
      </main>
    </div>
  )
}

function Side({ hub, route }: { hub: Hub; route: Route }) {
  const { data, scope, link } = hub
  const [text, setText] = useState('')
  const [open, setOpen] = useState<Set<string>>(new Set())
  const current = route.query.get('kind')
  const own = data.kinds.find((k) => k.kind === current)?.module
  useEffect(() => { if (own) setOpen((now) => new Set(now).add(own)) }, [own])
  const modules = useMemo(() => {
    const found = new Map<string, ArxmlKind[]>()
    for (const kind of data.kinds) {
      if (text && !kind.kind.toLowerCase().includes(text.toLowerCase())) continue
      found.set(kind.module, [...(found.get(kind.module) ?? []), kind])
    }
    return [...found]
  }, [data.kinds, text])
  const toggle = (name: string) => setOpen((now) => { const next = new Set(now); if (!next.delete(name)) next.add(name); return next })
  const folders = useMemo(() => foldersOf(data.files.filter((f) => f.configuration).map((f) => f.path)), [data.files])
  const waiting = data.files.filter((f) => f.state !== 'same').length
  const page = (view: string, name: string, badge?: ReactNode) => <a className={`side-link${route.view === view ? ' current' : ''}`} href={link(view)}><span>{name}</span>{badge}</a>
  return (
    <nav className="side" aria-label="Contents">
      {folders.length > 1 && (
        <div className="side-top">
          <select className="scope" aria-label="Files to work on" title="Variants often have containers with the same names. Choose a folder to change only one of them." value={scope} onChange={(e) => go(href(route.project, ARXML, route.view, { ...Object.fromEntries(route.query), in: e.target.value }))}>
            <option value="">All ARXML files</option>
            {folders.map((folder) => <option key={folder} value={folder}>{folder}</option>)}
          </select>
        </div>
      )}
      <div className="scroll">
        {page('overview', 'Overview', data.twice.length > 0 && <span className="badge" title="Numbers that are there twice">{plural(data.twice.length, 'number')} twice</span>)}
        {page('changes', 'Changed here', waiting > 0 && <span className="badge">{plural(waiting, 'file')}</span>)}
        {hub.edit && <>
          <h3>Lists</h3>
          {page('faults', 'Faults (Dem and FiM)')}
          {page('blocks', 'Blocks (NvM)')}
          {page('dids', 'DIDs (Dcm)')}
          {page('routines', 'Routines (Dcm)')}
          {page('network', 'From a DBC file')}
        </>}
        <h3>Containers</h3>
        {data.kinds.length > 12 && <input type="search" className="kind-filter" aria-label="Find a kind of container" placeholder="Find a kind of container" value={text} onChange={(e) => setText(e.target.value)} />}
        {modules.map(([module, kinds]) => {
          const isOpen = open.has(module) || !!text
          return (
            <div className="group" key={module}>
              <div className="group-head">
                <button className="fold" aria-expanded={isOpen} aria-label={`Containers of ${module}`} onClick={() => toggle(module)}><span aria-hidden>{isOpen ? '▾' : '▸'}</span></button>
                <button className="group-name" onClick={() => toggle(module)}>{module}</button>
                <span className="badge">{kinds.length}</span>
              </div>
              {isOpen && kinds.map((kind) => (
                <a key={kind.kind} className={`table-link${current === kind.kind ? ' current' : ''}`} href={link('table', { kind: kind.kind })} title={kind.kind}>
                  <span className="name">{kind.name}</span><span className="muted">{number(kind.count)}</span>
                </a>
              ))}
            </div>
          )
        })}
        {!modules.length && <p className="empty small">{text ? 'No kind of container has this in its name.' : 'None'}</p>}
      </div>
      {hub.edit && waiting > 0 && <SaveBar hub={hub} />}
    </nav>
  )
}

function SaveBar({ hub }: { hub: Hub }) {
  const { state, write, busy, error } = useWriter(hub)
  return (
    <div className="side-end save-bar">
      {state === 'conflict' ? <p className="warned small">A file was changed here and on the PC. <a href={hub.link('changes')}>Choose which one counts</a></p>
        : state === 'saved' ? <p className="small"><strong className="good">✓ Written to your folder.</strong> Now generate the code with your build tool, then click <strong>Refresh</strong> at the top.</p>
        : <button className="primary" disabled={busy} onClick={() => void write()}>{busy ? 'Writing…' : 'Save to my PC'}</button>}
      <ErrorText error={error} />
    </div>
  )
}

function Home({ hub }: { hub: Hub }) {
  const { data, link, edit } = hub
  const files = data.files.filter((f) => f.configuration)
  const broken = data.files.filter((f) => f.problem)
  const others = data.files.length - files.length - broken.length
  return (
    <div className="page">
      <h1>ARXML configuration</h1>
      {!data.files.length ? <p>There are no ARXML files in this project. Upload the folder that has the configuration too, for example <code>cfg</code> next to <code>gen</code>.</p> : (
        <>
          <p className="muted">Change the configuration here, and generate the code from it with your own build tool. Each change leaves all other lines of a file as they are.</p>
          <ol className="way-round">
            <li><strong>Change</strong><span>Open a kind of container on the left and click a value. Or change many at once in Excel{edit ? <>, with a list of <a href={link('faults')}>faults</a>, <a href={link('blocks')}>NvM blocks</a>, <a href={link('dids')}>DIDs</a> or <a href={link('routines')}>routines</a>, or from a <a href={link('network')}>DBC file</a></> : ''}.</span></li>
            <li><strong>Save to your PC</strong><span><a href={link('changes')}>Look at what changed</a>, and write it into your folder.</span></li>
            <li><strong>Generate</strong><span>Start your build tool as always.</span></li>
            <li><strong>Refresh</strong><span>Click it at the top. <strong>What changed</strong> next to it shows what your change did to the code.</span></li>
          </ol>
        </>
      )}
      {data.twice.length > 0 && (
        <><h2>Numbers that are there twice</h2>
          <p className="muted">Each of them should be there only once. Your build tool may refuse them, or give them other numbers by itself.</p>
          <table className="plain">
            <thead><tr><th>Number</th><th>Containers</th><th>Next free one</th></tr></thead>
            <tbody>{data.twice.slice(0, 200).map((t, i) => (
              <tr key={i}>
                <td>{t.column} <strong>{shownNumber(t)}</strong></td>
                <td>{t.containers.map((c, j) => <span key={j}>{j > 0 && ', '}<a href={link('table', { kind: t.kind, at: c.path, file: c.file })}>{c.name}</a></span>)}</td>
                <td>{t.free ?? <span className="muted">It has to be the right one</span>}</td>
              </tr>
            ))}</tbody>
          </table></>
      )}
      {broken.length > 0 && (
        <><h2>Files that cannot be changed here</h2>
          <table className="plain"><tbody>{broken.map((f) => <tr key={f.path}><td>{f.path}</td><td className="warned">{f.problem}</td></tr>)}</tbody></table></>
      )}
      {files.length > 0 && (
        <><h2>Files with a configuration</h2>
          <table className="plain">
            <thead><tr><th>File</th><th>Folder</th><th>State</th></tr></thead>
            <tbody>{files.map((f) => (
              <tr key={f.path}>
                <td>{fileName(f.path)}</td><td className="muted">{f.path.slice(0, -fileName(f.path).length - 1)}</td>
                <td>{f.state === 'same' ? <span className="muted">As on the PC</span> : <a href={link('changes')}>{f.state === 'conflict' ? 'Changed here and on the PC' : f.saved ? 'Saved, not refreshed yet' : 'Changed here'}</a>}</td>
              </tr>
            ))}</tbody>
          </table></>
      )}
      {others > 0 && <p className="muted small">{plural(others, 'other ARXML file')} {others === 1 ? 'has' : 'have'} no module configuration. If a container gets another name, references in them change too.</p>}
    </div>
  )
}
