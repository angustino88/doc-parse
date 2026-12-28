import { useQuery } from '@tanstack/react-query'
import { call, type Project, search, type Variant } from './api'
import type { Route } from './route'

/** All projects that this person can open, with the earlier versions of each one, the last one first. `own` is the one on the page: an administrator only sees its workspace when asking for it. */
export const useAll = (own: Project) => useQuery({
  queryKey: ['projects', 'all', own.workspace], queryFn: () => call<Project[]>(`/projects${search({ versions: true, also: own.workspace ?? '' })}`),
})

/** The project, for all of its versions. */
export const familyOf = (p: Project) => p.of ?? p.id
/** If the first one is an earlier version than the second one. The project itself is the last version. */
export const isBefore = (a?: Project, b?: Project) => !!a && !!b && familyOf(a) === familyOf(b) && a.id !== b.id && !!a.of && (!b.of || a.number! < b.number!)
export const inOrder = <T, U>(swap: boolean, a: T, b: U): [T | U, T | U] => (swap ? [b, a] : [a, b])

/** The variant to compare with: `in` is its project, `with` is the variant. Without them, the version before, or the first other one. */
export function useOther(route: Route, project: Project, variant: Variant, own: boolean) {
  const all = useAll(project)
  const projects = (all.data ?? []).map((p) => (p.id === project.id ? project : p))
  const read = (p?: Project) => (p?.variants ?? []).filter((v) => v.status === 'ready' && (own || p!.id !== project.id || v.id !== variant.id))
  const usable = projects.filter((p) => read(p).length > 0)
  const asked = route.query.get('in')
  const before = own ? undefined : usable.find((p) => isBefore(p, project) && read(p).some((v) => v.id === variant.id))
  const chosen = usable.find((p) => p.id === asked) ?? before ?? usable.find((p) => p.id === project.id) ?? usable[0]
  const variants = read(chosen)
  const wanted = route.query.get('with') ?? variant.id
  return { loaded: !!all.data, error: all.error, projects: usable, project: chosen, variants, variant: variants.find((v) => v.id === wanted) ?? variants.find((v) => v.name === variant.name) ?? variants[0], read }
}
type Other = ReturnType<typeof useOther>

/** Uploads often have the same name, so their time is there too. */
const time = (p: Project) => new Date(p.refreshed ?? p.created).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const named = (p: Project, own: Project) => `${p.name}${p.id === own.id ? ' (this one)' : `, ${time(p)}`}`

export function ChooseOther({ other, own, onChange }: { other: Other; own: Project; onChange: (project: string, variant: string) => void }) {
  if (!other.project || !other.variant) return null
  const { project, variant } = other
  const families = new Map<string, Project[]>()
  for (const p of other.projects) families.set(familyOf(p), [...(families.get(familyOf(p)) ?? []), p])
  return (
    <>
      <select aria-label="Upload" value={project.id} onChange={(e) => {
        const next = other.projects.find((p) => p.id === e.target.value)!
        const there = other.read(next)
        onChange(next.id, (there.find((v) => v.name === variant.name) ?? there[0]!).id)
      }}>
        {[...families].map(([family, members]) => (members.some((p) => p.of) ? (
          <optgroup key={family} label={members[0]!.name.replace(/ \(version \d+\)$/, '')}>
            {members.map((p) => <option key={p.id} value={p.id}>{p.of ? `${p.name}, ${time(p)}` : named(p, own)}</option>)}
          </optgroup>
        ) : <option key={family} value={members[0]!.id}>{named(members[0]!, own)}</option>))}
      </select>
      <select aria-label="Variant to compare with" value={variant.id} onChange={(e) => onChange(project.id, e.target.value)}>
        {other.variants.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
      </select>
    </>
  )
}
