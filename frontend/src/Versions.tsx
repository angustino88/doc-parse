import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { createPortal } from 'react-dom'
import { call, type Project } from './api'
import { Loading } from './Muncher'
import { useAll } from './Other'
import { href } from './route'
import { Dialog, ErrorText, plural } from './ui'

/** Each refresh keeps the version before. Here they are, with a way to what changed since then. */
export function Versions({ project, variant }: { project: Project; variant?: string }) {
  const [open, setOpen] = useState(false)
  if ((project.number ?? 1) < 2) return null
  return (
    <>
      <button className="quiet" onClick={() => setOpen(true)}>Version {project.number}</button>
      {open && createPortal(<List project={project} variant={variant} onClose={() => setOpen(false)} />, document.body)}
    </>
  )
}

function List({ project, variant, onClose }: { project: Project; variant?: string; onClose: () => void }) {
  const client = useQueryClient()
  const all = useAll(project)
  const keep = useMutation({
    mutationFn: ({ id, kept }: { id: string; kept: boolean }) => call<Project>(`/projects/${id}/keep`, 'POST', { kept }),
    onSettled: () => client.invalidateQueries({ queryKey: ['projects'] }),
  })
  const versions = (all.data ?? []).filter((p) => p.of === project.id)
  const about = (p: Project) => <><td className="muted">{new Date(p.refreshed ?? p.created).toLocaleString()}</td><td>{p.changed ? `${plural(p.changed, 'file')} changed` : (p.number ?? 1) === 1 ? 'First upload' : ''}</td></>
  return (
    <Dialog wide title={`Versions of “${project.name}”`} onClose={onClose}>
      <ErrorText error={all.error ?? keep.error} />
      {all.isPending && <Loading small text="Loading the versions" />}
      <table className="plain">
        <thead><tr><th>Version</th><th>Loaded</th><th>New in it</th><th title="It stays, also when there are many newer ones">Keep</th><th /></tr></thead>
        <tbody>
          <tr className="current"><td>{project.number} (now)</td>{about(project)}<td /><td /></tr>
          {versions.map((p) => {
            const same = p.variants.find((v) => v.id === variant && v.status === 'ready')
            return (
              <tr key={p.id}>
                <td><a href={href(p.id, same?.id)} onClick={onClose}>{p.number}</a></td>{about(p)}
                <td><input type="checkbox" aria-label={`Keep version ${p.number}`} checked={!!p.kept} disabled={keep.isPending || project.role === 'view'} onChange={(e) => keep.mutate({ id: p.id, kept: e.target.checked })} /></td>
                <td className="right">{same && <a className="button" href={href(project.id, variant, 'compare', { in: p.id, with: variant })} onClick={onClose}>What changed since</a>}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <p className="muted small">Each refresh keeps the version before. When there are too many, the oldest ones are deleted, but not those with a tick at Keep.</p>
    </Dialog>
  )
}
