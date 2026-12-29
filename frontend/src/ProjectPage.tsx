import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ApiError, call, type Project, type Variant } from './api'
import { ArxmlPage } from './Arxml'
import { Loading } from './Muncher'
import { Refresh } from './Refresh'
import { ARXML, go, href, type Route } from './route'
import { NoAccess } from './Sharing'
import { remember } from './spaces'
import { from } from './Start'
import { rememberTool, toolHref, TOOLS } from './tools'
import { ErrorText } from './ui'
import { VariantPage } from './VariantPage'
import { Versions } from './Versions'

export function ProjectPage({ route }: { route: Route }) {
  const id = route.project!
  const project = useQuery({
    queryKey: ['project', id],
    queryFn: () => call<Project>(`/projects/${encodeURIComponent(id)}`),
    // After an error, it can be shared meanwhile
    refetchInterval: ({ state }) => (state.error ? 5000 : state.data?.status === 'working' ? 700 : false),
  })
  // After a refresh, nothing that was asked for before is true for sure. What is still shown was not read again
  const client = useQueryClient()
  const refreshed = project.data?.refreshed
  const loaded = !!project.data
  const seen = useRef<{ refreshed?: string } | null>(null)
  useEffect(() => {
    if (!loaded) return
    if (seen.current && seen.current.refreshed !== refreshed) client.removeQueries({ type: 'inactive' })
    seen.current = { refreshed }
  }, [client, loaded, refreshed])
  // The lists of what can be compared say which variants were read
  const status = project.data?.status
  useEffect(() => { if (status) void client.invalidateQueries({ queryKey: ['projects'] }) }, [client, status, refreshed])
  // “All projects” goes back to the workspace of this one
  const workspace = project.data?.workspace
  useEffect(() => { if (workspace) remember(workspace) }, [workspace])
  const variants = project.data?.variants ?? []
  const chosen = variants.find((v) => v.id === route.variant)
  const first = variants.find((v) => v.status === 'ready')
  useEffect(() => {
    if (!route.variant && first) go(href(id, first.id), true)
  }, [route.variant, first, id])
  // Before the first code is generated, there is only the ARXML to work on
  const onlyArxml = status === 'ready' && !variants.length
  useEffect(() => { if (!route.variant && onlyArxml) go(href(id, ARXML), true) }, [route.variant, onlyArxml, id])

  // While a repository is loaded or an archive opened, some of the ARXML files are still missing
  const filesThere = status === 'ready' || variants.length > 0

  if (project.error instanceof ApiError && project.error.status === 404) return <NoAccess what="this project" of={{ project_id: id }} />
  if (project.error) return <main className="center"><ErrorText error={project.error} /><a href={href()}>All projects</a></main>
  if (!project.data) return <Loading text="Opening the project" />
  if (project.data.status === 'uploading') return <main className="center"><p>This upload is not complete.</p><a href={href()}>All projects</a></main>
  return (
    <>
      <Head project={project.data} route={route} />
      {route.variant === ARXML && filesThere ? <ArxmlPage key={id} route={route} project={project.data} />
        : chosen?.status === 'ready'
        ? <VariantPage key={chosen.id} route={route} project={project.data} variant={chosen} />
        : <NotReady project={project.data} variant={chosen} />}
    </>
  )
}

function Head({ project, route }: { project: Project; route: Route }) {
  const [slot, setSlot] = useState<HTMLElement | null>(null)
  useEffect(() => setSlot(document.getElementById('top-slot')), [])
  if (!slot) return null
  return createPortal(
    <>
      <span className="name project-name" title={from(project)}>{project.name}</span>
      {project.role === 'view' && <span className="tag">View only</span>}
      <nav className="parts-switch" aria-label="Tool">
        {project.status === 'ready' && !project.variants.length
          ? <a aria-disabled title="There is no generated code in this project yet">{TOOLS.code.name}</a>
          : <a href={toolHref('code', project.id, project.variants.find((v) => v.status === 'ready')?.id)} aria-current={route.variant !== ARXML || undefined} title={TOOLS.code.short} onClick={() => rememberTool('code')}>{TOOLS.code.name}</a>}
        <a href={toolHref('arxml', project.id)} aria-current={route.variant === ARXML || undefined} title={TOOLS.arxml.short} onClick={() => rememberTool('arxml')}>{TOOLS.arxml.name}</a>
      </nav>
      {project.variants.length > 0 && route.variant !== ARXML && (
        <select aria-label="Variant" value={route.variant ?? ''}
          onChange={(e) => go(href(project.id, e.target.value, ['compare', 'pair', 'source'].includes(route.view) ? undefined : route.view, { id: route.query.get('id') ?? undefined }))}>
          {!route.variant && <option value="">Choose a variant</option>}
          {project.variants.map((v) => <option key={v.id} value={v.id}>{v.name}{v.status === 'ready' ? '' : v.status === 'failed' ? ' (failed)' : ' (not read)'}</option>)}
        </select>
      )}
      {project.of ? <a className="button" href={href(project.of, route.variant)}>Go to the current version</a> : project.source.kind === 'upload' && (
        <>{project.role !== 'view' && <Refresh key={project.id} project={project} variant={route.variant} />}<Versions project={project} variant={route.variant} /></>
      )}
    </>, slot)
}

function NotReady({ project, variant }: { project: Project; variant?: Variant }) {
  const client = useQueryClient()
  const read = useMutation({
    mutationFn: (id: string) => call<Project>(`/projects/${project.id}/read`, 'POST', { variants: [id] }),
    onSuccess: (data) => client.setQueryData(['project', project.id], data),
  })
  if (project.status === 'working') {
    return (
      <Loading now text={project.step || 'Working'} progress={project.progress || undefined}>
        <p className="muted small">You can close this page. The work goes on.</p>
      </Loading>
    )
  }
  if (read.isPending) return <Loading now text="Reading the files" />
  const error = variant?.error || project.error
  return (
    <main className="center">
      {error ? <p className="error-text" role="alert">{error}</p> : variant
        ? <p>{variant.overlay ? `“${variant.name}” replaces some files of another variant, so it is only read when it is needed.` : 'This variant was not read yet.'}</p>
        : <p>This variant is not in the project.</p>}
      {variant && <button className="primary" onClick={() => read.mutate(variant.id)}>{variant.error ? 'Try it again' : 'Read it now'}</button>}
      <ErrorText error={read.error} />
      <a href={href()}>All projects</a>
    </main>
  )
}
