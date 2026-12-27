import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type DragEvent, type FormEvent, useRef, useState } from 'react'
import { call, type Project, send } from './api'
import { canKeep, filesOf, forget, pickFolder, remember } from './local'
import { ARCHIVES, batches, choose, fromDrop, fromInput, nameOf, type Picked } from './files'
import { go, href } from './route'
import { Dialog, ErrorText, number, plural } from './ui'

interface Info { github_hosts: string[]; max_upload_bytes: number }

export function Start() {
  return (
    <main className="start">
      <div className="intro">
        <h1>Review generated BSW configuration</h1>
        <p className="muted">Reads the C, header, CSV and ARXML files of a generated AUTOSAR basic software. See what changed between two versions, read the source with the meaning of each line, look up any event, DTC or signal, or download it all as Excel, Word or JSON.</p>
      </div>
      <div className="ways">
        <Upload />
        <GitHub />
      </div>
      <Projects />
    </main>
  )
}

function Upload() {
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
      project = await call<Project>('/projects', 'POST', { name, label: name })
      let done = 0
      for (const batch of batches(files)) {
        const form = new FormData()
        for (const { path, file } of batch) form.append('files', file, path)
        await send(`/projects/${project.id}/files`, form, (bytes) => setSent({ part: Math.min(1, (done + bytes) / (total || 1)), files: files.length }), control.signal)
        done += batch.reduce((sum, { file }) => sum + file.size, 0)
      }
      await call(`/projects/${project.id}/start`, 'POST')
      const kept = await folder?.catch(() => null)
      if (kept) await remember(project.id, kept)
      go(href(project.id))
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
        <>
          <p>{sent.part < 1 ? `Uploading ${plural(sent.files, 'file')}` : 'The server stores the files'}</p>
          <progress value={sent.part} />
          <div><button onClick={() => cancel.current?.abort()}>Cancel</button></div>
        </>
      ) : (
        <>
          <p>Drop a folder or an archive here, or choose one. The folder should have <code>gen</code> in it, and the headers next to it.</p>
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

function GitHub() {
  const info = useQuery({ queryKey: ['info'], queryFn: () => call<Info>('/info'), staleTime: Infinity })
  const [address, setAddress] = useState('')
  const [ref, setRef] = useState('')
  const [folder, setFolder] = useState('')
  const [token, setToken] = useState('')
  const load = useMutation({
    mutationFn: () => call<Project>('/projects/github', 'POST', { address, ref, folder, token }),
    onSuccess: (project) => go(href(project.id)),
  })
  const submit = (event: FormEvent) => { event.preventDefault(); load.mutate() }
  return (
    <section className="way">
      <h2>From GitHub</h2>
      <form onSubmit={submit}>
        <label>Address of the repository
          <input required value={address} onChange={(e) => setAddress(e.target.value)} placeholder={`https://${info.data?.github_hosts[0] ?? 'github.com'}/owner/name`} />
        </label>
        <div className="pair">
          <label>Branch, tag or commit<input value={ref} onChange={(e) => setRef(e.target.value)} placeholder="Default branch" /></label>
          <label>Folder with the configurations<input value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="All folders" /></label>
        </div>
        <label>Token, for a private repository
          <input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} />
        </label>
        <p className="muted small">The token needs to read the contents of the repository and nothing else. It is used once and not stored.</p>
        <div><button className="primary" disabled={load.isPending}>Load</button></div>
      </form>
      <ErrorText error={load.error} />
    </section>
  )
}

const WORDS = { uploading: 'Upload not complete', working: 'Being read', ready: 'Ready', failed: 'Failed' }

function Projects() {
  const client = useQueryClient()
  const projects = useQuery({
    queryKey: ['projects'],
    queryFn: () => call<Project[]>('/projects'),
    refetchInterval: ({ state }) => (state.data?.some((p) => p.status === 'working') ? 1000 : false),
  })
  const example = useMutation({ mutationFn: () => call<Project>('/projects/example', 'POST'), onSuccess: (project) => go(href(project.id)) })
  const [deleting, setDeleting] = useState<Project | null>(null)
  const [picked, setPicked] = useState<string[]>([])
  const pick = (id: string) => setPicked((now) => (now.includes(id) ? now.filter((i) => i !== id) : [...now, id].slice(-2)))
  const pair = (projects.data ?? []).filter((p) => picked.includes(p.id)).sort((a, b) => loaded(a).localeCompare(loaded(b)))
  const remove = useMutation({
    mutationFn: (id: string) => call(`/projects/${id}`, 'DELETE'),
    onSuccess: (_, id) => { setDeleting(null); void forget(id); void client.invalidateQueries({ queryKey: ['projects'] }) },
  })
  return (
    <section className="projects">
      <div className="tools"><h2>Projects</h2><span className="spacer" />
        {(projects.data?.length ?? 0) > 1 && (pair.length === 2 ? <a className="button primary" href={compareHref(pair[0]!, pair[1]!)}>Compare these two</a> : <span className="muted small">Tick two to compare them</span>)}
        <button disabled={example.isPending} onClick={() => example.mutate()}>Try the example</button></div>
      <ErrorText error={projects.error ?? example.error} />
      {projects.data?.length === 0 && <p className="empty">Nothing here yet. The example has invented data and shows what the tool does.</p>}
      {!!projects.data?.length && (
        <table className="plain">
          <thead><tr><th className="tick" /><th>Name</th><th>From</th><th>Variants</th><th>Loaded</th><th>State</th><th /></tr></thead>
          <tbody>
            {projects.data.map((p) => (
              <tr key={p.id}>
                <td className="tick"><input type="checkbox" aria-label={`Compare ${p.name}`} disabled={!ready(p).length} checked={picked.includes(p.id)} onChange={() => pick(p.id)} /></td>
                <td><a href={href(p.id)}>{p.name}</a></td>
                <td className="muted">{from(p)}</td>
                <td>{p.variants.map((v) => v.name).join(', ')}</td>
                <td className="muted">{new Date(loaded(p)).toLocaleString()}</td>
                <td className={p.status === 'failed' ? 'error-text' : ''}>{WORDS[p.status]}</td>
                <td className="right"><button className="quiet" onClick={() => setDeleting(p)}>Delete</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {deleting && (
        <Dialog title={`Delete “${deleting.name}”?`} onClose={() => setDeleting(null)}>
          <p>The files, their earlier versions, and everything that was read from them are deleted for everybody who uses this server.</p>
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
