import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { call, type Check, type Difference, exportAddress, type Found, type Index, type Module, type Note, type Project, search, type Table, type Variant, variantPath } from './api'
import { Defines } from './Defines'
import { ObjectView } from './ObjectView'
import { go, href, type Route, tableHref } from './route'
import { Source } from './Source'
import { TableView } from './TableView'
import { Dialog, ErrorText, fileName, number, SearchField, State } from './ui'

export interface Place { file: string; line: number }

export function VariantPage({ route, project, variant }: { route: Route; project: Project; variant: Variant }) {
  const path = variantPath(project.id, variant.id)
  const index = useQuery({ queryKey: [path, variant.summary], queryFn: () => call<Index>(path), staleTime: Infinity })
  const [source, setSource] = useState<Place | null>(null)
  const [saving, setSaving] = useState(false)
  if (index.error) return <main className="center"><ErrorText error={index.error} /></main>
  if (!index.data) return null
  const data = index.data
  const id = route.query.get('id')
  const table = data.tables.find((t) => t.id === id)
  const page = { path, route, data, show: setSource }
  const row = route.query.get('row')
  return (
    <div className="variant">
      <Side {...page} onSave={() => setSaving(true)} />
      <main className="content">
        {route.view === 'table' ? (table ? (table.groups.length > 0 && row !== null ? <ObjectView key={`${table.id} ${row}`} {...page} table={table} position={Number(row)} /> : <TableView key={table.id} {...page} table={table} />) : <p className="empty">This table is not in this variant.</p>)
          : route.view === 'defines' ? <Defines {...page} />
          : route.view === 'checks' ? <Checks checks={data.checks} />
          : route.view === 'notes' ? <Notes path={path} show={setSource} />
          : route.view === 'compare' ? <Compare project={project} variant={variant} route={route} />
          : route.view === 'module' ? <ModuleView {...page} module={data.modules.find((m) => m.name === id)} />
          : <Overview {...page} project={project} />}
      </main>
      {source && <Source path={path} place={source} onClose={() => setSource(null)} />}
      {saving && <Download project={project} variant={variant} modules={data.modules} onClose={() => setSaving(false)} />}
    </div>
  )
}

interface PageProps { path: string; route: Route; data: Index; show: (place: Place) => void }

function Side({ path, route, data, onSave }: PageProps & { onSave: () => void }) {
  const [words, setWords] = useState('')
  const [open, setOpen] = useState<Set<string>>(new Set(['Overview']))
  const current = route.query.get('id')
  const byModule = useMemo(() => {
    const found = new Map<string, Table[]>()
    for (const table of data.tables) found.set(table.module, [...(found.get(table.module) ?? []), table])
    return found
  }, [data])
  const own = data.tables.find((t) => t.id === current)?.module ?? (route.view === 'module' ? current : null)
  useEffect(() => { if (own) setOpen((now) => new Set(now).add(own)) }, [own])
  const toggle = (name: string) => setOpen((now) => { const next = new Set(now); if (!next.delete(name)) next.add(name); return next })
  const link = (view: string, text: string, count?: number, bad?: boolean) => (
    <a className={`side-link${route.view === view ? ' current' : ''}`} href={href(route.project, route.variant, view)}>
      <span>{text}</span>{count !== undefined && <span className={bad ? 'badge bad' : 'badge'}>{number(count)}</span>}
    </a>
  )
  const { checks } = data.summary
  return (
    <nav className="side" aria-label="Contents">
      <div className="side-top">
        <SearchField value={words} onChange={setWords} label="Search names" />
        <button className="primary" onClick={onSave}>Download</button>
      </div>
      {words.trim().length >= 2 ? <Results path={path} words={words.trim()} route={route} data={data} /> : (
        <div className="scroll">
          {link('overview', 'Overview')}
          {link('checks', 'Checks', checks.failed || checks.ok, checks.failed > 0)}
          {link('defines', 'Defines')}
          {link('notes', 'Notes', data.summary.problems)}
          {link('compare', 'Compare variants')}
          <Group name="Overview" title="Objects" tables={byModule.get('Overview') ?? []} open={open} toggle={toggle} route={route} />
          <h3>Modules</h3>
          {data.modules.filter((m) => m.configured).map((m) => (
            <Group key={m.name} name={m.name} title={m.name} tables={byModule.get(m.name) ?? []} open={open} toggle={toggle} route={route} />
          ))}
        </div>
      )}
    </nav>
  )
}

function Group({ name, title, tables, open, toggle, route }: { name: string; title: string; tables: Table[]; open: Set<string>; toggle: (name: string) => void; route: Route }) {
  const isOpen = open.has(name)
  const current = route.query.get('id')
  return (
    <div className="group">
      <div className={`group-head${current === name ? ' current' : ''}`}>
        <button className="fold" aria-expanded={isOpen} aria-label={`Tables of ${title}`} onClick={() => toggle(name)}><span aria-hidden>{isOpen ? '▾' : '▸'}</span></button>
        {name === 'Overview' ? <button className="group-name" onClick={() => toggle(name)}>{title}</button> : <a className="group-name" href={href(route.project, route.variant, 'module', { id: name })}>{title}</a>}
        <span className="badge">{tables.length}</span>
      </div>
      {isOpen && tables.map((t) => (
        <a key={t.id} className={`table-link${current === t.id ? ' current' : ''}`} href={tableHref(route, t.id)} title={t.title || t.symbol}>
          <span className="name">{label(t)}</span><span className="muted">{number(t.rows)}</span>
        </a>
      ))}
    </div>
  )
}

const label = (t: Table) => (t.module === 'Overview' ? t.title : t.symbol)

function Results({ path, words, route, data }: { path: string; words: string; route: Route; data: Index }) {
  const found = useQuery({ queryKey: [path, 'search', words], queryFn: () => call<Found>(`${path}/search${search({ q: words })}`), placeholderData: (last) => last })
  const titles = useMemo(() => new Map(data.tables.map((t) => [t.id, t])), [data])
  if (!found.data) return <div className="scroll"><ErrorText error={found.error} /></div>
  const { tables, rows, macros, rows_total, macros_total } = found.data
  const title = (id: string) => { const t = titles.get(id); return t ? label(t) : id }
  return (
    <div className="scroll results">
      {!tables.length && !rows.length && !macros.length && <p className="empty">No table, row or define has this in its name. The filter of a table also finds values.</p>}
      {!!tables.length && <h3>Tables</h3>}
      {tables.map((id) => <a key={id} href={tableHref(route, id)}>{title(id)}</a>)}
      {!!rows.length && <h3>Rows{rows_total > rows.length && ` (first ${rows.length} of ${number(rows_total)})`}</h3>}
      {rows.map((r) => <a key={`${r.table}:${r.row}`} href={tableHref(route, r.table, r.row)}>{r.name}<small className="muted">{title(r.table)}, {r.row}</small></a>)}
      {!!macros.length && <h3>Defines{macros_total > macros.length && ` (first ${macros.length} of ${number(macros_total)})`}</h3>}
      {macros.map((m, i) => <a key={i} href={href(route.project, route.variant, 'defines', { q: m.name })}>{m.name}<small className="muted">{m.raw}</small></a>)}
    </div>
  )
}

function Overview({ route, data, project }: PageProps & { project: Project }) {
  const { summary, modules, variant } = data
  const groups = [...new Set(modules.map((m) => m.group))]
  const count = (name: string) => data.tables.filter((t) => t.module === name).length
  const missing = modules.filter((m) => !m.configured)
  return (
    <div className="page">
      <h1>{variant.name}</h1>
      <p className="muted">{variant.folder}{project.source.commit && `, commit ${project.source.commit.slice(0, 12)}`}</p>
      <dl className="facts">
        <div><dt>Files read</dt><dd>{number(summary.files)}</dd></div>
        <div><dt>Tables</dt><dd>{number(summary.tables)}</dd></div>
        <div><dt>Rows</dt><dd>{number(summary.rows)}</dd></div>
        <div><dt>Checks</dt><dd><a href={href(route.project, route.variant, 'checks')}>{summary.checks.failed ? <span className="error-text">{summary.checks.failed} failed</span> : `${summary.checks.ok} passed`}</a></dd></div>
      </dl>
      <h2>Objects</h2>
      <p className="muted">Each of them brings together what all files say about one event, one DTC, one CAN message.</p>
      <ul className="cards">
        {data.tables.filter((t) => t.module === 'Overview').map((t) => (
          <li key={t.id}><a href={tableHref(route, t.id)}><strong>{t.title}</strong><span className="muted">{number(t.rows)}</span></a></li>
        ))}
      </ul>
      <h2>Modules</h2>
      <table className="plain">
        <thead><tr><th>Module</th><th>What it does</th><th>Version</th><th>Generator</th><th className="right">Tables</th></tr></thead>
        {groups.map((group) => {
          const own = modules.filter((m) => m.group === group && m.configured)
          return own.length > 0 && (
            <tbody key={group}>
              <tr className="group-row"><th colSpan={5}>{group}</th></tr>
              {own.map((m) => (
                <tr key={m.name}>
                  <td><a href={href(route.project, route.variant, 'module', { id: m.name })}>{m.name}</a></td>
                  <td>{m.about}</td><td>{m.version}</td><td>{m.generator}</td><td className="right">{count(m.name)}</td>
                </tr>
              ))}
            </tbody>
          )
        })}
      </table>
      {missing.length > 0 && <p className="muted">Not configured in this project: {missing.map((m) => m.name).join(', ')}.</p>}
    </div>
  )
}

function ModuleView({ route, data, module, show }: PageProps & { module?: Module }) {
  if (!module) return <p className="empty">This module is not in this variant.</p>
  const tables = data.tables.filter((t) => t.module === module.name)
  return (
    <div className="page">
      <h1>{module.name}</h1>
      <p>{module.about}</p>
      <dl className="facts">
        {module.version && <div><dt>Version</dt><dd>{module.version}</dd></div>}
        {module.generator && <div><dt>Generator</dt><dd>{module.generator}</dd></div>}
        {module.editors.length > 0 && <div><dt>Editor</dt><dd>{module.editors.join(', ')}</dd></div>}
      </dl>
      <p><a href={href(route.project, route.variant, 'defines', { module: module.name })}>Defines of {module.name}</a></p>
      <h2>Tables</h2>
      {tables.length ? (
        <table className="plain">
          <thead><tr><th>Name</th><th className="right">Rows</th><th>Type</th><th>File</th></tr></thead>
          <tbody>{tables.map((t) => (
            <tr key={t.id}>
              <td><a href={tableHref(route, t.id)}>{t.symbol}</a>{t.title && <span className="muted"> {t.title}</span>}</td>
              <td className="right">{number(t.rows)}</td><td className="muted">{t.type}</td>
              <td>{t.file && <button className="link" title={t.file} onClick={() => show({ file: t.file, line: Math.max(1, t.line) })}>{fileName(t.file)}</button>}</td>
            </tr>
          ))}</tbody>
        </table>
      ) : <p className="muted">There are only defines in the files of this module.</p>}
      <h2>Files</h2>
      <ul className="files">{module.files.map((f) => <li key={f}><button className="link" onClick={() => show({ file: f, line: 1 })}>{f}</button></li>)}</ul>
    </div>
  )
}

function Checks({ checks }: { checks: Check[] }) {
  const order = { failed: 0, ok: 1, skipped: 2 }
  return (
    <div className="page">
      <h1>Checks</h1>
      <p className="muted">These have to be true when everything was read correctly and all files fit together. One that failed is either a mistake in the configuration, files from different versions, or a form of code that the tool does not know yet.</p>
      <ul className="checks">
        {[...checks].sort((a, b) => order[a.state] - order[b.state]).map((c) => (
          <li key={c.id}>
            <State state={c.state} />
            <div><strong>{c.title}</strong> <span className="muted">{c.detail}</span>
              {c.examples.length > 0 && <ul>{c.examples.map((text, i) => <li key={i}>{text}</li>)}</ul>}
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}

function Notes({ path, show }: { path: string; show: (place: Place) => void }) {
  const notes = useQuery({ queryKey: [path, 'notes'], queryFn: () => call<Note[]>(`${path}/diagnostics`), staleTime: Infinity })
  const open = (text: string) => {
    const match = /^(.*):(\d+)$/.exec(text)
    if (match) show({ file: match[1]!, line: Number(match[2]) })
  }
  return (
    <div className="page">
      <h1>Notes</h1>
      <p className="muted">What was missing or could not be calculated. Names without a value are normal when only the generated files were loaded: their values are in the headers of the static code.</p>
      <ErrorText error={notes.error} />
      {notes.data?.length === 0 && <p className="empty">There is nothing to say.</p>}
      {!!notes.data?.length && (
        <table className="plain">
          <thead><tr><th>Level</th><th>What</th><th>Name</th><th className="right">Times</th><th>Where</th></tr></thead>
          <tbody>{notes.data.map((n, i) => (
            <tr key={i}>
              <td className={n.level === 'error' ? 'error-text' : n.level === 'warning' ? 'warned' : 'muted'}>{n.level}</td>
              <td>{n.about}</td><td className="mono">{n.text}</td><td className="right">{number(n.count)}</td>
              <td>{n.places.slice(0, 3).map((p) => <button key={p} className="link" title={p} onClick={() => open(p)}>{fileName(p)}</button>)}</td>
            </tr>
          ))}</tbody>
        </table>
      )}
    </div>
  )
}

function Compare({ project, variant, route }: { project: Project; variant: Variant; route: Route }) {
  const others = project.variants.filter((v) => v.status === 'ready' && v.id !== variant.id)
  const other = others.find((v) => v.id === route.query.get('with')) ?? others[0]
  const [words, setWords] = useState('')
  const [all, setAll] = useState(false)
  const result = useQuery({
    queryKey: ['compare', project.id, variant.id, other?.id],
    queryFn: () => call<Difference>(`/projects/${project.id}/compare${search({ a: variant.id, b: other!.id })}`),
    enabled: !!other,
  })
  if (!other) return <div className="page"><h1>Compare variants</h1><p className="muted">This needs a second variant that was read. Choose it at the top of the page first.</p></div>
  const fits = (text: string) => words.toLowerCase().split(/\s+/).every((word) => text.toLowerCase().includes(word))
  const tables = result.data?.tables.filter((t) => (all || t.a !== t.b) && fits(t.id)) ?? []
  const macros = result.data?.macros.filter((m) => fits(m.name)) ?? []
  const size = (value: number | null) => (value === null ? <span className="muted">not there</span> : number(value))
  return (
    <div className="page">
      <h1>Compare variants</h1>
      <div className="tools">
        <strong>{variant.name}</strong> with
        <select aria-label="Other variant" value={other.id} onChange={(e) => go(href(project.id, variant.id, 'compare', { with: e.target.value }), true)}>
          {others.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
        </select>
        <SearchField value={words} onChange={setWords} label="Filter by name" />
        <label className="check"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />Tables with the same size too</label>
      </div>
      <ErrorText error={result.error} />
      {result.data && (
        <>
          <h2>Rows in the tables</h2>
          {tables.length ? (
            <table className="plain"><thead><tr><th>Table</th><th className="right">{variant.name}</th><th className="right">{other.name}</th></tr></thead>
              <tbody>{tables.map((t) => <tr key={t.id}><td>{t.id}</td><td className="right">{size(t.a)}</td><td className="right">{size(t.b)}</td></tr>)}</tbody></table>
          ) : <p className="muted">All of these tables have the same number of rows.</p>}
          <h2>Settings that differ</h2>
          {macros.length ? (
            <table className="plain"><thead><tr><th>Module</th><th>Name</th><th>{variant.name}</th><th>{other.name}</th></tr></thead>
              <tbody>{macros.slice(0, 500).map((m) => (
                <tr key={`${m.module}.${m.name}`}><td>{m.module}</td><td className="mono">{m.name}</td>
                  <td className="mono">{m.a ?? <span className="muted">not there</span>}</td><td className="mono">{m.b ?? <span className="muted">not there</span>}</td></tr>
              ))}</tbody></table>
          ) : <p className="muted">All of these settings are the same.</p>}
          {macros.length > 500 && <p className="muted">These are the first 500 of {number(result.data.macros_total)}. Filter by name to see others.</p>}
        </>
      )}
    </div>
  )
}

const KINDS = [
  ['xlsx', 'Excel', 'All rows. One sheet for each table, with links between them.'],
  ['docx', 'Word', 'To read and print, or to import into Confluence. It has the first rows of long tables.'],
  ['json', 'JSON', 'Everything as data for other programs, with the links between the tables.'],
] as const

function Download({ project, variant, modules, onClose }: { project: Project; variant: Variant; modules: Module[]; onClose: () => void }) {
  const names = ['Overview', ...modules.filter((m) => m.configured).map((m) => m.name)]
  const [chosen, setChosen] = useState(() => new Set(names))
  const list = names.filter((name) => chosen.has(name))
  const toggle = (name: string) => setChosen((now) => { const next = new Set(now); if (!next.delete(name)) next.add(name); return next })
  return (
    <Dialog title={`Download ${variant.name}`} onClose={onClose}>
      <fieldset>
        <legend>What is in it</legend>
        <div className="buttons"><button onClick={() => setChosen(new Set(names))}>All</button><button onClick={() => setChosen(new Set())}>None</button></div>
        <div className="modules">
          {names.map((name) => <label key={name} className="check"><input type="checkbox" checked={chosen.has(name)} onChange={() => toggle(name)} />{name === 'Overview' ? 'Objects' : name}</label>)}
        </div>
      </fieldset>
      <ul className="kinds">
        {KINDS.map(([kind, name, text]) => (
          <li key={kind}>
            <a className={`button${list.length ? '' : ' disabled'}`} aria-disabled={!list.length} download
              href={list.length ? exportAddress(project.id, variant.id, kind, list.length === names.length ? [] : list) : undefined}>{name}</a>
            <span className="muted">{text}</span>
          </li>
        ))}
      </ul>
      <p className="muted small">A large project takes some seconds until the download starts.</p>
    </Dialog>
  )
}
