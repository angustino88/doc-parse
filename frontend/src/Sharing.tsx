import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from 'react'
import { type AccessRequest, ApiError, call, type Member, type Person, type Project, type Role, search, type Workspace } from './api'
import { useAlone, useMe } from './Login'
import { Loading } from './Muncher'
import { href } from './route'
import { EVERYONE, joinAddress, linkTo, placeAddress, remember } from './spaces'
import { Dialog, ErrorText, plural, Popup } from './ui'

/** `also`: one that an administrator can open without taking part in it. */
export const useSpaces = (also: string) => useQuery({
  queryKey: ['workspaces', also], queryFn: () => call<Workspace[]>(`/workspaces${search({ also: also === EVERYONE ? '' : also })}`),
  placeholderData: keepPreviousData, refetchInterval: 15_000,
})

/** Everything that can be different after somebody has changed a workspace. */
function useRefreshAll() {
  const client = useQueryClient()
  return () => Promise.all(['workspaces', 'members', 'access-requests', 'projects', 'project'].map((key) => client.invalidateQueries({ queryKey: [key] })))
}

// Choosing a workspace

const RIGHTS: Record<Role, string> = { view: 'view only', edit: 'can edit', owner: '' }

export function SpaceMenu({ all, current }: { all: Workspace[]; current: Workspace | typeof EVERYONE }) {
  const [open, setOpen] = useState(false)
  const [everything, setEverything] = useState(false)
  const admin = useMe().data?.admin
  const local = useAlone()
  const others = useQuery({ queryKey: ['workspaces', '', 'everything'], queryFn: () => call<Workspace[]>('/workspaces?everything=true'), enabled: open && everything })
  const close = () => setOpen(false)
  const news = all.filter((w) => w.is_new && w !== current)
  const known = new Set(all.map((w) => w.id))
  const own = all.filter((w) => w.mine)
  const shared = all.filter((w) => !w.mine && w.role !== 'owner')
  const asAdmin = [...all.filter((w) => !w.mine && w.role === 'owner'), ...(others.data ?? []).filter((w) => !known.has(w.id))]
  const row = (w: Workspace) => (
    <li key={w.id}>
      <a href={placeAddress(w.id)} aria-current={w === current || undefined} onClick={close}>
        <span className="name">{w.name}</span>
        {w.is_new && w !== current && <span className="tag new">New</span>}
        <span className="muted small">{w.mine ? (w.members ? `Shared with ${w.members}, ` : '') : `${[w.owner, RIGHTS[w.role]].filter(Boolean).join(', ')}, `}{plural(w.projects, 'project')}</span>
      </a>
    </li>
  )
  return (
    <Popup open={open} onClose={close} button={
      <button className="space-button" aria-expanded={open} title="Choose a workspace" onClick={() => setOpen(!open)}>
        <span className="name">{current === EVERYONE ? 'Shared with everyone' : current.name}</span><span aria-hidden>▾</span>{news.length > 0 && <span className="tag new">{news.length} new</span>}
      </button>
    }>
      <nav className="space-menu" aria-label="Workspaces">
        <h3>My workspaces</h3>
        <ul>{own.map(row)}</ul>
        {shared.length > 0 && <><h3>Shared with me</h3><ul>{shared.map(row)}</ul></>}
        {asAdmin.length > 0 && <><h3>{local ? 'Of people who signed in' : 'Open as an administrator'}</h3><ul>{asAdmin.map(row)}</ul></>}
        <ErrorText error={others.error} />
        {!local && <ul className="apart"><li><a href={placeAddress(EVERYONE)} aria-current={current === EVERYONE || undefined} onClick={close}>Shared with everyone</a></li></ul>}
        {admin && !everything && <button className="quiet" onClick={() => setEverything(true)}>Show the workspaces of all people</button>}
        <NewSpace done={close} />
      </nav>
    </Popup>
  )
}

function NewSpace({ done }: { done: () => void }) {
  const refresh = useRefreshAll()
  const [name, setName] = useState('')
  const create = useMutation({
    mutationFn: () => call<Workspace>('/workspaces', 'POST', { name }),
    onSuccess: async (w) => { await refresh(); location.hash = placeAddress(w.id); done() },
  })
  return (
    <form onSubmit={(e) => { e.preventDefault(); if (name.trim()) create.mutate() }}>
      <div className="line"><input aria-label="Name of the new workspace" placeholder={useAlone() ? 'New workspace' : 'New workspace, for example a team'} maxLength={80} value={name} onChange={(e) => { setName(e.target.value); create.reset() }} />
        <button disabled={!name.trim() || create.isPending}>Create</button></div>
      <ErrorText error={create.error} />
    </form>
  )
}

// Who can open a workspace

const Rights = ({ label, edit, disabled, set }: { label: string; edit: boolean; disabled?: boolean; set: (edit: boolean) => void }) => (
  <select aria-label={label} value={edit ? 'edit' : 'view'} disabled={disabled} onChange={(e) => set(e.target.value === 'edit')}>
    <option value="view">Can view</option>
    <option value="edit">Can edit</option>
  </select>
)

/** The name, the people and the end of a workspace. Its owner and administrators can change them, others can leave. */
export function SpaceDialog({ space, onClose }: { space: Workspace; onClose: () => void }) {
  const refresh = useRefreshAll()
  const me = useMe().data
  const local = useAlone()
  const mine = space.role === 'owner' // as the owner or as an administrator
  const base = `/workspaces/${space.id}`
  const [name, setName] = useState(space.name)
  const [username, setUsername] = useState('')
  const [edit, setEdit] = useState(false)
  const [ending, setEnding] = useState(false)
  const members = useQuery({ queryKey: ['members', space.id], queryFn: () => call<Member[]>(`${base}/members`) })
  const rename = useMutation({ mutationFn: () => call<Workspace>(base, 'PATCH', { name }), onSuccess: (w) => { setName(w.name); return refresh() } })
  const share = useMutation({ mutationFn: (body: { username: string; can_edit: boolean }) => call(`${base}/members`, 'PUT', body), onSettled: refresh })
  const remove = useMutation({ mutationFn: (user: string) => call(`${base}/members/${user}`, 'DELETE'), onSettled: refresh })
  const end = useMutation({
    mutationFn: () => call(mine ? base : `${base}/members/${me!.id}`, 'DELETE'),
    onSuccess: async () => { remember(''); location.hash = '#/'; onClose(); await refresh() },
  })
  const text = username.trim()
  const found = useQuery({ queryKey: ['people', text], queryFn: () => call<Person[]>(`/people${search({ q: text })}`), enabled: mine && text.length > 1, placeholderData: keepPreviousData })
  const offered = text.length > 1 ? (found.data ?? []).filter((x) => !members.data?.some((m) => m.username === x.username)) : []
  const add = (who: string) => share.mutate({ username: who, can_edit: edit }, { onSuccess: () => setUsername('') })
  const save = (e: FormEvent) => { e.preventDefault(); if (name.trim() && name !== space.name) rename.mutate() }
  return (
    <Dialog title={`Workspace “${space.name}”`} onClose={onClose}>
      {mine && (
        <form className="line" onSubmit={save}>
          <input aria-label="Name of the workspace" value={name} maxLength={80} onChange={(e) => { setName(e.target.value); rename.reset() }} />
          <button disabled={!name.trim() || name === space.name || rename.isPending}>Rename</button>
        </form>
      )}
      {!local && <h3>Who can open it</h3>}
      {!local && <ul className="people">
        <li><span className="who">{space.owner}{space.mine && ' (you)'}</span><span className="muted">Owner</span></li>
        {members.data?.map((x) => (
          <li key={x.user_id}>
            <span className="who">{x.name}{x.user_id === me?.id && ' (you)'} <span className="muted small">{x.username}</span></span>
            {mine ? (
              <><Rights label={`What ${x.name} can do`} edit={x.can_edit} disabled={share.isPending} set={(can_edit) => share.mutate({ username: x.username, can_edit })} />
                <button className="quiet" disabled={remove.isPending} aria-label={`Stop sharing with ${x.name}`} onClick={() => remove.mutate(x.user_id)}>Remove</button></>
            ) : <span className="muted">{x.can_edit ? 'Can edit' : 'Can view'}</span>}
          </li>
        ))}
      </ul>}
      {mine && !local && (
        <>
          <form className="line" onSubmit={(e) => { e.preventDefault(); if (text) add(text) }}>
            <input aria-label="Name of the person" placeholder="Name or user name of a person" autoComplete="off" value={username} onChange={(e) => { setUsername(e.target.value); share.reset() }} />
            <Rights label="What this person can do" edit={edit} set={setEdit} />
            <button className="primary" disabled={!text || share.isPending}>Share</button>
          </form>
          {offered.length > 0 && (
            <ul className="offered" aria-label="People with this name">
              {offered.map((x) => <li key={x.username}><button disabled={share.isPending} onClick={() => add(x.username)}><strong>{x.name}</strong> <span className="muted small">{x.username}</span></button></li>)}
            </ul>
          )}
          <p className="muted small">They must have signed in here once. Who can edit may also upload, refresh, review, move and delete projects.</p>
        </>
      )}
      <ErrorText error={rename.error ?? share.error ?? remove.error ?? members.error} />
      {!local && <SpaceLink space={space} mine={mine} refresh={refresh} />}
      {me?.admin && <NewOwner space={space} done={onClose} />}
      {!(mine && space.first) && (ending ? (
        <div className="ending">
          <p>{mine ? `“${space.name}” is deleted${local ? '' : ' for everybody'}, with ${plural(space.projects, 'project')} and their versions and reviews. This cannot be undone.` : `Only ${space.owner} can let you in again.`}</p>
          <ErrorText error={end.error} />
          <div className="buttons"><button className="danger" disabled={end.isPending} onClick={() => end.mutate()}>{mine ? 'Delete everything in it' : 'Leave'}</button><button onClick={() => setEnding(false)}>{mine ? 'Keep it' : 'Stay'}</button></div>
        </div>
      ) : <div><button className="danger" onClick={() => setEnding(true)}>{mine ? 'Delete workspace' : 'Leave workspace'}</button></div>)}
    </Dialog>
  )
}

type LinkAccess = 'off' | 'view' | 'edit'

/** Who has no access can ask for it with the link. The owner can also let everybody in who has it. */
function SpaceLink({ space, mine, refresh }: { space: Workspace; mine: boolean; refresh: () => Promise<unknown> }) {
  const set = useMutation({ mutationFn: (access: LinkAccess) => call(`/workspaces/${space.id}/link`, 'PUT', { access }), onSuccess: refresh })
  const access: LinkAccess = !space.link_key ? 'off' : space.link_edit ? 'edit' : 'view'
  const link = linkTo(space.link_key ? joinAddress(space) : placeAddress(space.id))
  return (
    <>
      <h3>Link</h3>
      <div className="line">
        {mine && (
          <select aria-label="Who can open the link" value={access} disabled={set.isPending} onChange={(e) => set.mutate(e.target.value as LinkAccess)}>
            <option value="off">Only the people above can open it</option>
            <option value="view">Everybody who signs in with it can view</option>
            <option value="edit">Everybody who signs in with it can edit</option>
          </select>
        )}
        <CopyLink key={link} link={link} />
      </div>
      <p className="muted small">{!mine ? 'It opens for the people above. Others can ask for access.' : access === 'off' ? 'Others can ask you for access when they open it.' : 'Who opens it is added to the people above. When you switch it off, this link never works again, but the people stay.'}</p>
      <ErrorText error={set.error} />
    </>
  )
}

function CopyLink({ link }: { link: string }) {
  const [state, setState] = useState<'' | 'copied' | 'failed'>('')
  const copy = async () => {
    try { await navigator.clipboard.writeText(link); setState('copied') } catch { setState('failed') }
  }
  // If the browser does not allow it, the link is there to copy by hand
  return state === 'failed' ? <input readOnly autoFocus aria-label="Link" value={link} onFocus={(e) => e.target.select()} />
    : <button type="button" onClick={() => void copy()}>{state ? 'Link copied' : 'Copy link'}</button>
}

function NewOwner({ space, done }: { space: Workspace; done: () => void }) {
  const refresh = useRefreshAll()
  const [username, setUsername] = useState('')
  const pass = useMutation({
    mutationFn: () => call<Workspace>(`/workspaces/${space.id}/owner`, 'PUT', { username }),
    onSuccess: async (w) => { await refresh(); location.hash = placeAddress(w.id); done() },
  })
  return (
    <>
      <h3>Change the owner</h3>
      <form className="line" onSubmit={(e) => { e.preventDefault(); if (username.trim()) pass.mutate() }}>
        <input aria-label="User name of the new owner" placeholder="User name of the new owner" value={username} onChange={(e) => { setUsername(e.target.value); pass.reset() }} />
        <button disabled={!username.trim() || pass.isPending}>Make owner</button>
      </form>
      <p className="muted small">{space.owner} can still edit it.{space.first && ` This is the first workspace of ${space.owner}, which everybody needs, so its projects go to a new one.`}</p>
      <ErrorText error={pass.error} />
    </>
  )
}

// One project

/** The link to a project, whether everyone can view it, and in which workspace it is. */
export function ProjectDialog({ project, all, onClose }: { project: Project; all: Workspace[]; onClose: () => void }) {
  const refresh = useRefreshAll()
  const base = `/projects/${project.id}`
  const share = useMutation({ mutationFn: (shared: boolean) => call(`${base}/shared`, 'PUT', { shared }), onSettled: refresh })
  const move = useMutation({ mutationFn: (workspace: string) => call(`${base}/workspace`, 'PUT', { workspace }), onSuccess: () => { onClose(); return refresh() } })
  const own = all.find((w) => w.id === project.workspace)
  const targets = all.filter((w) => w.role !== 'view')
  const local = useAlone()
  return (
    <Dialog title={`${local ? 'Move' : 'Share'} “${project.name}”`} onClose={onClose}>
      {!local && <div className="line"><CopyLink link={linkTo(href(project.id))} /><span className="muted small">{project.shared ? 'It opens for everybody who signs in.' : `It opens for the people of ${own ? `“${own.name}”` : 'its workspace'}. Others can ask for access.`}</span></div>}
      {!local && project.role === 'owner' && <label className="check"><input type="checkbox" checked={project.shared} disabled={share.isPending} onChange={(e) => share.mutate(e.target.checked)} />Everybody who signs in here can view it</label>}
      {project.role !== 'view' && targets.length > 1 && (
        <label className="line">Workspace
          <select value={project.workspace ?? ''} disabled={move.isPending} onChange={(e) => move.mutate(e.target.value)}>
            {targets.map((w) => <option key={w.id} value={w.id}>{w.name}{w.mine ? '' : ` (${w.owner})`}</option>)}
          </select>
        </label>
      )}
      {!local && <p className="muted small">To share it with chosen people, share its workspace, or move it to a workspace that they can open.</p>}
      <ErrorText error={share.error ?? move.error} />
    </Dialog>
  )
}

// Getting in

/** Somebody has a link, but cannot open what it leads to. The page that shows this looks again by itself. */
export function NoAccess({ what, of }: { what: string; of: { workspace_id: string } | { project_id: string } }) {
  const ask = useMutation({ mutationFn: () => call('/access-requests', 'POST', of) })
  if (useAlone()) return <main className="center"><h1>There is nothing here</h1><p>What this address leads to does not exist any more.</p><a className="button" href="#/">All projects</a></main>
  return (
    <main className="center">
      <h1>You cannot open {what}</h1>
      {ask.isSuccess
        ? <p role="status"><strong>If it exists, its owner was asked.</strong> This page opens by itself when you get access. You can also come back later.</p>
        : <p>It does not exist any more, or nobody has shared it with you yet.</p>}
      <ErrorText error={ask.error} />
      <div className="buttons">
        {!ask.isSuccess && <button className="primary" disabled={ask.isPending} onClick={() => ask.mutate()}>Ask for access</button>}
        <a className="button" href="#/">All projects</a>
      </div>
    </main>
  )
}

/** The link of a workspace that lets people in. */
export function JoinSpace({ id, link }: { id: string; link: string }) {
  const refresh = useRefreshAll()
  const join = useMutation({
    mutationFn: () => call(`/workspaces/${id}/join`, 'POST', { key: link }),
    onSuccess: async () => { await refresh(); location.replace(placeAddress(id)) }, // "back" shall not join again
  })
  const { mutate } = join
  const asked = useRef(false)
  useEffect(() => { if (!asked.current) { asked.current = true; mutate() } }, [mutate])
  if (join.error instanceof ApiError && join.error.status === 404) return <NoAccess what="this workspace" of={{ workspace_id: id }} />
  return join.error ? <main className="center"><ErrorText error={join.error} /><a href="#/">All projects</a></main> : <Loading text="Opening the workspace" />
}

/** What others ask the owner of a workspace. */
export function AccessRequests() {
  const refresh = useRefreshAll()
  const { data } = useQuery({ queryKey: ['access-requests'], queryFn: () => call<AccessRequest[]>('/access-requests'), refetchInterval: 15_000 })
  const answer = useMutation({
    mutationFn: ({ x, give }: { x: AccessRequest; give: 'view' | 'edit' | null }) => (give
      ? call(`/workspaces/${x.workspace_id}/members`, 'PUT', { username: x.username, can_edit: give === 'edit' })
      : call(`/workspaces/${x.workspace_id}/requests/${x.user_id}`, 'DELETE')),
    onSettled: refresh,
  })
  if (!data?.length) return null
  const button = (x: AccessRequest, text: ReactNode, give: 'view' | 'edit' | null) => <button disabled={answer.isPending} onClick={() => answer.mutate({ x, give })}>{text}</button>
  return (
    <section className="access-requests" aria-label="People who ask for access">
      {data.map((x) => (
        <div key={`${x.workspace_id} ${x.user_id}`} className="tools">
          <span title={x.username}><strong>{x.name}</strong> asks for access to <strong>{x.workspace}</strong>{x.project && `, to open ${x.project}`}</span>
          <span className="spacer" />{button(x, 'Can view', 'view')}{button(x, 'Can edit', 'edit')}{button(x, 'No', null)}
        </div>
      ))}
      <ErrorText error={answer.error} />
    </section>
  )
}
