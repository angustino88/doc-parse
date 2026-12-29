import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type DragEvent, type FormEvent, useEffect, useRef, useState } from 'react'
import { call, type Project, search, send, type Workspace } from './api'
import { canKeep, filesOf, forget, pickFolder, remember as rememberFolder } from './local'
import { ARCHIVES, batches, choose, fromDrop, fromInput, nameOf, type Picked } from './files'
import { useAlone } from './Login'
import { Loading } from './Muncher'
import { go, href } from './route'
import { AccessRequests, NoAccess, ProjectDialog, SpaceDialog, SpaceMenu, useSpaces } from './Sharing'
import { currentOf, EVERYONE, inSpace, remember, remembered } from './spaces'
import { readTool, rememberTool, type Tool, toolHref, TOOLS } from './tools'
import { Dialog, ErrorText, number, plural } from './ui'

interface Info { github_hosts: string[]; max_upload_bytes: number }

/** `at` is the workspace of the address. Without it, this is the one that was open last. */
export function Start({ at }: { at?: string }) {
  const client = useQueryClient()
  const chosen = at ?? remembered()
  const spaces = useSpaces(chosen)
  const local = useAlone()
  const [sharing, setSharing] = useState(false)
  const [tool, setTool] = useState(readTool)
  const choose = (next: Tool) => { setTool(next); rememberTool(next) }
  const all = spaces.data
  const current = all && currentOf(all, chosen)
  const own = current && current !== EVERYONE ? current : null
  const there = at === EVERYONE || own?.id === at
  useEffect(() => { if (at && there) remember(at) }, [at, there])
  const unseen = own?.is_new ? own.id : null
  useEffect(() => {
    if (unseen) void call(`/workspaces/${unseen}/seen`, 'PUT').then(() => client.invalidateQueries({ queryKey: ['workspaces'] }), () => {})
  }, [client, unseen])

  if (!all || !current) return spaces.error ? <main className="center"><ErrorText error={spaces.error} /></main> : <Loading text="Opening the workspace" />
  if (at && !there) return spaces.isPlaceholderData ? null : <NoAccess what="this workspace" of={{ workspace_id: at }} />
  return (
    <main className="start">
      <div className="intro">
        <h1>Change and review BSW configuration</h1>
        <p className="muted">Choose a tool, then load or open a project. Both tools work on the same project, and you can switch between them at its top.</p>
      </div>
      <div className="tool-cards" role="group" aria-label="Tool">
        {(Object.keys(TOOLS) as Tool[]).map((key) => (
          <button key={key} aria-pressed={tool === key} onClick={() => choose(key)}>
            <span className="tool-name">{TOOLS[key].name}{tool === key && <span className="tool-chosen">✓ Chosen</span>}</span>
            <strong>{TOOLS[key].short}</strong>
            <span className="muted">{TOOLS[key].says}</span>
          </button>
        ))}
      </div>
      <AccessRequests />
      <div className="space-bar">
        <span className="muted">Workspace</span>
        <SpaceMenu all={all} current={current} />
        {own && <button onClick={() => setSharing(true)}>{local ? 'Edit' : own.role === 'owner' ? 'Share' : 'People'}</button>}
        {own && !own.mine && <span className="muted small">of {own.owner}{own.role === 'view' && ', view only'}</span>}
      </div>
      {own && own.role !== 'view' && <div className="ways"><Upload key={own.id} space={own.id} tool={tool} /><Repository space={own.id} tool={tool} /></div>}
      <Projects key={own?.id ?? EVERYONE} all={all} current={current} tool={tool} />
      {sharing && own && <SpaceDialog key={`people ${own.id}`} space={own} onClose={() => setSharing(false)} />}
    </main>
  )
}

function Upload({ space, tool }: { space: string; tool: Tool }) {
  const info = useQuery({ queryKey: ['info'], queryFn: () => call<Info>('/info'), staleTime: Infinity })
  const [over, setOver] = useState(false)
  const [sent, setSent] = useState<{ part: number; files: number } | null>(null)
  const [error, setError] = useState<unknown>(null)
  const cancel = useRef<AbortController | null>(null)

  const upload = async (picked: Picked[] | Promise<Picked[]>, folder?: Promise<FileSystemDirectoryHandle | null>) => {
    setError(null)
    let project: Project | undefined
    try {
      const files = choose(await picked)
      if (!files.length) throw new Error('There are no C, header, CSV, TXT or ARXML files, and no archive.')
      const total = files.reduce((sum, { file }) => sum + file.size, 0)
      const most = info.data?.max_upload_bytes ?? Infinity
      if (total > most) throw new Error(`These files have ${number(Math.ceil(total / 1e6))} MB. At most ${number(most / 1e6)} MB can be uploaded.`)
      const control = (cancel.current = new AbortController())
      setSent({ part: 0, files: files.length })
      const name = nameOf(files)
      project = await call<Project>(`/projects${search({ workspace: space })}`, 'POST', { name, label: name })
      let done = 0
      for (const batch of batches(files)) {
        const form = new FormData()
        for (const { path, file } of batch) form.append('files', file, path)
        await send(`/projects/${project.id}/files`, form, (bytes) => setSent({ part: Math.min(1, (done + bytes) / (total || 1)), files: files.length }), control.signal)
        done += batch.reduce((sum, { file }) => sum + file.size, 0)
      }
      await call(`/projects/${project.id}/start`, 'POST')
      const kept = await folder?.catch(() => null)
      if (kept) await rememberFolder(project.id, kept)
      go(toolHref(readTool(), project.id)) // it can be chosen while the files are sent
    } catch (problem) {
      if (project) call(`/projects/${project.id}`, 'DELETE').catch(() => {}) // half an upload is of no use
      if ((problem as Error).name !== 'AbortError') setError(problem)
      setSent(null)
    }
  }

  const drop = (event: DragEvent) => {
    event.preventDefault()
    setOver(false)
    if (sent) return
    // Both at once: after the first wait, the list is empty
    const { items } = event.dataTransfer
    const handle = items.length === 1 ? items[0]!.getAsFileSystemHandle?.() : undefined
    void upload(fromDrop(items), handle?.then((h) => (h?.kind === 'directory' ? (h as FileSystemDirectoryHandle) : null)))
  }

  return (
    <section className={`way drop${over ? ' over' : ''}`} onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={drop}>
      <h2>Upload</h2>
      {sent ? (
        <Loading now text={sent.part < 1 ? `Uploading ${plural(sent.files, 'file')}` : 'The server stores the files'} progress={sent.part < 1 ? sent.part : undefined}>
          <button onClick={() => cancel.current?.abort()}>Cancel</button>
        </Loading>
      ) : (
        <>
          <p>Drop a folder or an archive here, or choose one. {tool === 'arxml'
            ? <>The folder should have the ARXML files in it, for example <code>cfg</code>. With <code>gen</code> in it too, you see later what your change did to the code.</>
            : <>The folder should have <code>gen</code> in it, and the headers next to it.</>}</p>
          <div className="buttons">
            <Choose label="Choose a folder" folder onChosen={upload} />
            <Choose label="Choose an archive" onChosen={upload} />
          </div>
          <p className="muted small">ZIP, TAR, TGZ. Only files that are needed leave this PC when you choose a folder. When they change, <strong>Refresh</strong> in the project loads them again.</p>
        </>
      )}
      <ErrorText error={error} />
    </section>
  )
}

function Choose({ label, folder, onChosen }: { label: string; folder?: boolean; onChosen: (files: Picked[] | Promise<Picked[]>, folder?: Promise<FileSystemDirectoryHandle>) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const open = async () => {
    if (!folder || !canKeep()) { input.current?.click(); return }
    try {
      const chosen = await pickFolder()
      if (chosen) onChosen(filesOf(chosen), Promise.resolve(chosen))
    } catch { input.current?.click() } // the browser has the picker but does not allow it here
  }
  return (
    <>
      <button className={folder ? 'primary' : ''} onClick={() => void open()}>{label}</button>
      <input ref={input} type="file" hidden aria-label={label} multiple={!folder} accept={folder ? undefined : [...ARCHIVES, '.gz', '.xz', '.bz2'].join()}
        {...(folder ? { webkitdirectory: '' } : {})}
        onChange={(e) => { onChosen(fromInput(e.target.files ?? [])); e.target.value = '' }} />
    </>
  )
}

function Repository({ space, tool }: { space: string; tool: Tool }) {
  const info = useQuery({ queryKey: ['info'], queryFn: () => call<Info>('/info'), staleTime: Infinity })
  const [address, setAddress] = useState('')
  const [ref, setRef] = useState('')
  const [folder, setFolder] = useState('')
  const [token, setToken] = useState('')
  const load = useMutation({
    mutationFn: () => call<Project>(`/projects/github${search({ workspace: space })}`, 'POST', { address, ref, folder, token }),
    onSuccess: (project) => go(toolHref(tool, project.id)),
  })
  const submit = (event: FormEvent) => { event.preventDefault(); load.mutate() }
  const hosts = info.data?.github_hosts ?? ['github.com']
  const bitbucket = hosts.includes('bitbucket.org')
  const services = [hosts.some((h) => h !== 'bitbucket.org') && 'GitHub', bitbucket && 'Bitbucket'].filter(Boolean).join(' or ')
  return (
    <section className="way">
      <h2>From {services}</h2>
      {load.isPending || load.isSuccess ? <Loading now text={`Loading from ${/^(https?:\/\/)?([^/@]*@)?bitbucket\.org\b/i.test(address.trim()) ? 'Bitbucket' : 'GitHub'}`} /> : <form onSubmit={submit}>
        <label>Address of the repository
          <input required value={address} onChange={(e) => setAddress(e.target.value)} placeholder={`https://${hosts[0]}/owner/name`} />
        </label>
        <p className="muted small">It can also be the link of a folder on {services}. Then only this folder and the headers around it are loaded.</p>
        <div className="pair">
          <label>Branch, tag or commit<input value={ref} onChange={(e) => setRef(e.target.value)} placeholder="Default branch" /></label>
          <label>Folder with the configurations<input value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="All folders" /></label>
        </div>
        <label>Token, for a private repository
          <input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} />
        </label>
        <p className="muted small">The token needs to read the contents of the repository and nothing else. It is used once and not stored.{bitbucket && ' For Bitbucket, this is an API token with the scope read:repository:bitbucket, or an access token of the repository.'}</p>
        <div><button className="primary">Load</button></div>
      </form>}
      <ErrorText error={load.error} />
    </section>
  )
}

const WORDS = { uploading: 'Upload not complete', working: 'Being read', ready: 'Ready', failed: 'Failed' }

function Projects({ all, current, tool }: { all: Workspace[]; current: Workspace | typeof EVERYONE; tool: Tool }) {
  const client = useQueryClient()
  const local = useAlone()
  const space = current === EVERYONE ? null : current
  const alone = !!space?.mine && !space.members // then nobody has to say who uploaded something
  const projects = useQuery({
    queryKey: ['projects', 'list', space?.id],
    queryFn: () => call<Project[]>(`/projects${search({ also: space?.id })}`),
    select: (found) => found.filter((p) => inSpace(p, current, all)),
    refetchInterval: ({ state }) => (state.data?.some((p) => p.status === 'working') ? 1000 : false),
  })
  const example = useMutation({ mutationFn: () => call<Project>(`/projects/example${search({ workspace: space?.id })}`, 'POST'), onSuccess: (project) => go(toolHref(tool, project.id)) })
  const [deleting, setDeleting] = useState<Project | null>(null)
  const [sharing, setSharing] = useState('')
  const shared = projects.data?.find((p) => p.id === sharing)
  const [picked, setPicked] = useState<string[]>([])
  const pick = (id: string) => setPicked((now) => (now.includes(id) ? now.filter((i) => i !== id) : [...now, id].slice(-2)))
  const pair = (projects.data ?? []).filter((p) => picked.includes(p.id)).sort((a, b) => loaded(a).localeCompare(loaded(b)))
  const remove = useMutation({
    mutationFn: (id: string) => call(`/projects/${id}`, 'DELETE'),
    onSuccess: (_, id) => { setDeleting(null); void forget(id); for (const key of ['projects', 'workspaces']) void client.invalidateQueries({ queryKey: [key] }) },
  })
  return (
    <section className="projects">
      <div className="tools"><h2>Projects</h2><span className="muted">open in {TOOLS[tool].name}</span><span className="spacer" />
        {(projects.data?.length ?? 0) > 1 && (pair.length === 2 ? <a className="button primary" href={compareHref(pair[0]!, pair[1]!)}>Compare these two</a> : <span className="muted small">Tick two to compare them</span>)}
        {space && space.role !== 'view' && <button disabled={example.isPending} onClick={() => example.mutate()}>Try the example</button>}</div>
      <ErrorText error={projects.error ?? example.error} />
      {projects.isPending && <Loading small text="Loading the projects" />}
      {projects.data?.length === 0 && <p className="empty">{!space ? 'Nobody has shared a project with everyone yet.' : space.role === 'view' ? 'Nothing here yet.' : 'Nothing here yet. The example has invented data and shows what the tool does.'}</p>}
      {!!projects.data?.length && (
        <table className="plain">
          <thead><tr><th className="tick" /><th>Name</th><th>From</th><th>Variants</th><th>Loaded</th><th>State</th><th /></tr></thead>
          <tbody>
            {projects.data.map((p) => (
              <tr key={p.id}>
                <td className="tick"><input type="checkbox" aria-label={`Compare ${p.name}`} disabled={!ready(p).length} checked={picked.includes(p.id)} onChange={() => pick(p.id)} /></td>
                <td><a href={toolHref(tool, p.id)}>{p.name}</a>{p.shared && space && <> <span className="tag" title="Everybody who signs in can view it">For everyone</span></>}</td>
                <td className="muted">{from(p)}{!alone && p.added_by && ` by ${p.added_by}`}</td>
                <td>{p.variants.map((v) => v.name).join(', ')}</td>
                <td className="muted">{new Date(loaded(p)).toLocaleString()}</td>
                <td className={p.status === 'failed' ? 'error-text' : ''}>{p.status === 'working' ? <Loading small now text={WORDS.working} /> : WORDS[p.status]}</td>
                <td className="right actions">{(!local || all.length > 1) && <button className="quiet" onClick={() => setSharing(p.id)}>{local ? 'Move' : p.role === 'view' ? 'Share' : 'Share or move'}</button>}{p.role !== 'view' && <button className="quiet" onClick={() => setDeleting(p)}>Delete</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {shared && <ProjectDialog project={shared} all={all} onClose={() => setSharing('')} />}
      {deleting && (
        <Dialog title={`Delete “${deleting.name}”?`} onClose={() => setDeleting(null)}>
          <p>The files, their earlier versions, and everything that was read from them are deleted{!local && ' for everybody who can open it'}.</p>
          <ErrorText error={remove.error} />
          <div className="buttons"><button className="danger" disabled={remove.isPending} onClick={() => remove.mutate(deleting.id)}>Delete</button><button onClick={() => setDeleting(null)}>Keep it</button></div>
        </Dialog>
      )}
    </section>
  )
}

const loaded = (p: Project) => p.refreshed ?? p.created
const ready = (p: Project) => p.variants.filter((v) => v.status === 'ready')

/** From the older one to the newer one, in a variant that both have. */
function compareHref(a: Project, b: Project): string {
  const [one, two] = [ready(a), ready(b)]
  const first = one.find((v) => two.some((w) => w.name === v.name)) ?? one[0]!
  return href(a.id, first.id, 'compare', { in: b.id, with: (two.find((v) => v.name === first.name) ?? two[0]!).id })
}

export function from({ source }: Project): string {
  if (source.kind !== 'github') return source.kind === 'example' ? 'Example' : 'Upload'
  const commit = source.commit ? ` @ ${source.commit.slice(0, 8)}` : ''
  return `${source.address?.replace(/^https:\/\//, '')}${commit}`
}
