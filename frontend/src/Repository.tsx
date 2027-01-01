import { useMutation, useQuery } from '@tanstack/react-query'
import { type FormEvent, useEffect, useId, useMemo, useRef, useState } from 'react'
import { call, type Info, type Project, search } from './api'
import { useMe } from './Login'
import { Loading } from './Muncher'
import { byProject, type Configuration, firstTicks, type Found, keepUsed, nameIn, plainAddress, readUsed, services, type Submodule, suggestName, type Used, usedOf, withUsed } from './repositories'
import { go, href } from './route'
import { ErrorText, plural } from './ui'

const MANY = 12 // configurations, from which on there is a field to find one

/** Loads configurations from GitHub or Bitbucket: first the address, then what of it. */
export function Repository({ space }: { space: string }) {
  const info = useQuery({ queryKey: ['info'], queryFn: () => call<Info>('/info'), staleTime: Infinity })
  const hosts = info.data?.github_hosts ?? ['github.com']
  const user = useMe().data?.id ?? ''
  const [used, setUsed] = useState(() => readUsed(user))
  const keep = (all: Used[]) => { setUsed(all); keepUsed(user, all) }
  const [from, setFrom] = useState({ address: '', ref: '', token: '' })
  const [found, setFound] = useState<Found | null>(null)
  const look = useMutation({
    mutationFn: () => call<Found>('/repository', 'POST', from),
    onSuccess: (x) => { setFound(x); keep(withUsed(used, x)) },
  })
  const id = useId()
  if (!hosts.length) return null
  const set = (some: Partial<typeof from>) => setFrom({ ...from, ...some })
  const submit = (event: FormEvent) => { event.preventDefault(); look.mutate() }
  return (
    <section className="way">
      <h2>From {services(hosts)}</h2>
      {found
        ? <Choose key={found.commit} space={space} found={found} token={from.token} before={used.find((u) => u.address === found.address)?.folders}
            update={setFound} back={() => setFound(null)} loaded={(folders) => keep(withUsed(used, found, folders))} />
        : look.isPending ? <Loading now text="Looking for configurations" /> : (
          <form onSubmit={submit}>
            <label>Address of the repository
              <input required maxLength={2000} list={`${id}-addresses`} value={from.address} onChange={(e) => set({ address: e.target.value })} placeholder={`https://${hosts[0]}/owner/name`} />
            </label>
            <datalist id={`${id}-addresses`}>{used.map((u) => <option key={u.address} value={u.address} />)}</datalist>
            <p className="muted small">It can also be the link of a folder or a branch, as the browser shows it.{used.length > 0 && <> The field offers what you used before. <button type="button" className="link" onClick={() => keep([])}>Forget it</button></>}</p>
            <label>Branch, tag or commit<input maxLength={300} list={`${id}-refs`} value={from.ref} onChange={(e) => set({ ref: e.target.value })} placeholder="Default branch" /></label>
            <datalist id={`${id}-refs`}>{usedOf(used, from.address)?.refs.map((r) => <option key={r} value={r} />)}</datalist>
            <label>Token, for a private repository
              <input type="password" autoComplete="off" maxLength={4000} value={from.token} onChange={(e) => set({ token: e.target.value })} />
            </label>
            <p className="muted small">It only needs to read the contents of the repository. It is used for this import and not stored.{hosts.includes('bitbucket.org') && ' For bitbucket.org, this is an API token with the scope read:repository:bitbucket, or an access token of the repository.'}</p>
            <div><button className="primary">Show the configurations</button></div>
          </form>
        )}
      {!found && <ErrorText error={look.error} />}
    </section>
  )
}

interface Chosen { space: string; found: Found; token: string; before?: string[]; update: (to: Found) => void; back: () => void; loaded: (folders: string[]) => void }

function Choose({ space, found, token, before, update, back, loaded }: Chosen) {
  const [ticked, setTicked] = useState<ReadonlySet<string>>(() => firstTicks(found, before))
  const [name, setName] = useState<string | null>(null) // null: as suggested
  const [text, setText] = useState('')
  const [entered, setEntered] = useState<Record<string, string>>({}) // tokens for submodules, by their addresses
  const tokens = Object.entries(entered).filter(([, t]) => t.trim()).map(([address, t]) => ({ address, token: t }))
  const missing = found.modules.filter((m) => m.why)
  const folders = found.configurations.map((c) => c.folder).filter((f) => ticked.has(f))
  const again = useMutation({
    // The same commit, also when somebody has changed the branch meanwhile
    mutationFn: () => call<Found>('/repository', 'POST', { address: found.address, ref: found.commit, token, tokens }),
    onSuccess: ({ configurations, modules }) => update({ ...found, configurations, modules }),
  })
  const shownName = name ?? suggestName(found, ticked)
  const load = useMutation({
    mutationFn: () => call<Project>(`/projects/github${search({ workspace: space })}`, 'POST', {
      address: found.address, ref: found.ref, commit: found.commit, name: shownName, folders, missing: missing.map((m) => m.path), token, tokens,
    }),
    onSuccess: (project) => { loaded(folders); go(href(project.id)) },
  })
  const shown = useMemo(() => {
    const words = text.toLowerCase().split(/\s+/).filter(Boolean)
    return byProject(found.configurations.filter((c) => words.every((w) => c.folder.toLowerCase().includes(w))))
  }, [found, text])
  const tick = (some: Configuration[], on: boolean) => {
    const next = new Set(ticked)
    for (const { folder } of some) if (on) next.add(folder); else next.delete(folder)
    setTicked(next)
  }
  if (load.isPending || load.isSuccess) return <Loading now text="Starting" />
  return (
    <form onSubmit={(event) => { event.preventDefault(); if (folders.length) load.mutate() }}>
      <p className="wrap"><strong>{plainAddress(found.address)}</strong> <span className="tag">{found.ref === found.commit ? 'commit' : found.ref}</span> <span className="muted" title={found.commit}>{found.commit.slice(0, 8)}</span> <button type="button" className="link" onClick={back}>Change</button></p>
      {found.folder && !found.configurations.some((c) => c.chosen) && <p className="warned small">There is no configuration in “{found.folder}”. {found.configurations.length > 0 && 'These are in the rest of the repository.'}</p>}
      {found.configurations.length > MANY && <input type="search" aria-label="Find a configuration" placeholder="Find a configuration" value={text} onChange={(e) => setText(e.target.value)} />}
      <div className="configurations" role="group" aria-label="Configurations">
        {shown.map(([project, all]) => (
          <div key={project}>
            <label className="check"><Tick some={all.some((c) => ticked.has(c.folder))} all={all.every((c) => ticked.has(c.folder))} set={(on) => tick(all, on)} /><strong className="wrap">{project || found.name}</strong></label>
            <ul>{all.map((c) => (
              <li key={c.folder}><label className="check" title={c.folder}>
                <input type="checkbox" checked={ticked.has(c.folder)} onChange={(e) => tick([c], e.target.checked)} />
                <span className="wrap">{nameIn(c, found.name)}</span>
                <span className="muted small">{plural(c.files, 'file')}{c.boards.length > 0 && `, also for ${c.boards.join(', ')}`}</span>
              </label></li>
            ))}</ul>
          </div>
        ))}
        {!shown.length && <p className="empty">{text ? 'Nothing has this in its name.' : 'No configuration was found.'}</p>}
      </div>
      {missing.length > 0 && <Missing modules={missing} entered={entered} set={(address, to) => setEntered({ ...entered, [address]: to })} read={() => again.mutate()} reading={again.isPending} ready={tokens.length > 0} error={again.error} />}
      <label>Name of the project<input required maxLength={200} value={shownName} onChange={(e) => setName(e.target.value)} /></label>
      <div className="buttons">
        <button className="primary" disabled={!folders.length || again.isPending}>Load</button>
        <span className="muted small" role="status">{folders.length ? `${plural(folders.length, 'configuration')}, with the headers around ${folders.length === 1 ? 'it' : 'them'}` : 'Tick what you want to load'}</span>
      </div>
      <ErrorText error={load.error} />
    </form>
  )
}

/** For all of a group. With a line in it when only some are ticked */
function Tick({ some, all, set }: { some: boolean; all: boolean; set: (on: boolean) => void }) {
  const box = useRef<HTMLInputElement>(null)
  useEffect(() => { box.current!.indeterminate = some && !all }, [some, all])
  return <input ref={box} type="checkbox" checked={all} onChange={(e) => set(e.target.checked)} />
}

/** Submodules that could not be read. One that another token can perhaps read has a field for it, once for each repository. */
function Missing({ modules, entered, set, read, reading, ready, error }: { modules: Submodule[]; entered: Record<string, string>; set: (address: string, to: string) => void; read: () => void; reading: boolean; ready: boolean; error: unknown }) {
  const needs = modules.filter((m) => m.needs_token)
  return (
    <div className="missing">
      <p>{plural(modules.length, 'submodule')} could not be read. Without the headers in {modules.length === 1 ? 'it' : 'them'}, some values can be missing.</p>
      <ul>{modules.map((m) => (
        <li key={m.path} className="wrap"><strong>{m.path}</strong> @ {m.commit.slice(0, 8)}{m.address && ` (${plainAddress(m.address)})`}: {m.why}
          {needs.find((n) => n.address === m.address) === m && <input type="password" autoComplete="off" maxLength={4000} aria-label={`Token for ${plainAddress(m.address)}`} placeholder={`Token for ${plainAddress(m.address)}`} value={entered[m.address] ?? ''} onChange={(e) => set(m.address, e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); if (ready && !reading) read() } }} />}
        </li>
      ))}</ul>
      {needs.length > 0 && (reading ? <Loading small now text="Reading the submodules" /> : <div className="buttons"><button type="button" disabled={!ready} onClick={read}>Read again</button><span className="small">A token is also tried for the other submodules on the same server, and not stored.</span></div>)}
      <ErrorText error={error} />
    </div>
  )
}
