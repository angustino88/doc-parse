import { useQuery } from '@tanstack/react-query'
import { call, type Project, type Variant } from './api'
import type { Route } from './route'

/** The variant to compare with: `in` is its project, `with` is the variant. Without them, the first other one. */
export function useOther(route: Route, project: Project, variant: Variant, own: boolean) {
  const all = useQuery({ queryKey: ['projects'], queryFn: () => call<Project[]>('/projects') })
  const projects = (all.data ?? []).map((p) => (p.id === project.id ? project : p))
  const read = (p?: Project) => (p?.variants ?? []).filter((v) => v.status === 'ready' && (own || p!.id !== project.id || v.id !== variant.id))
  const usable = projects.filter((p) => read(p).length > 0)
  const asked = route.query.get('in') ?? project.id
  const chosen = usable.find((p) => p.id === asked) ?? usable[0]
  const variants = read(chosen)
  const wanted = route.query.get('with') ?? variant.id
  return { loaded: !!all.data, error: all.error, projects: usable, project: chosen, variants, variant: variants.find((v) => v.id === wanted) ?? variants.find((v) => v.name === variant.name) ?? variants[0], read }
}
type Other = ReturnType<typeof useOther>

/** Uploads often have the same name, so their time is there too. */
const named = (p: Project, own: Project) => `${p.name}${p.id === own.id ? ' (this one)' : `, ${new Date(p.refreshed ?? p.created).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}`}`

export function ChooseOther({ other, own, onChange }: { other: Other; own: Project; onChange: (project: string, variant: string) => void }) {
  if (!other.project || !other.variant) return null
  const { project, variant } = other
  return (
    <>
      <select aria-label="Upload" value={project.id} onChange={(e) => {
        const next = other.projects.find((p) => p.id === e.target.value)!
        const there = other.read(next)
        onChange(next.id, (there.find((v) => v.name === variant.name) ?? there[0]!).id)
      }}>
        {other.projects.map((p) => <option key={p.id} value={p.id}>{named(p, own)}</option>)}
      </select>
      <select aria-label="Variant to compare with" value={variant.id} onChange={(e) => onChange(project.id, e.target.value)}>
        {other.variants.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
      </select>
    </>
  )
}
