/** What the page knows about repositories on GitHub and Bitbucket. The server reads them. */

/** `folder`: with the generated files. `project`: the one around “gen”. `boards`: they replace some files of it. `chosen`: the link leads to it */
export interface Configuration { folder: string; project: string; files: number; boards: string[]; chosen: boolean }
/** A folder that is a repository of its own. `why`: it cannot be read */
export interface Submodule { path: string; commit: string; address: string; why: string; needs_token: boolean }
export interface Found {
  address: string; name: string; ref: string; commit: string; tag: boolean
  /** Of the link, if there is one */
  folder: string
  configurations: Configuration[]; modules: Submodule[]
}

/** An own server can have any name, which then does not say what it is. */
export function services(hosts: string[]): string {
  const bitbucket = (host: string) => /bitbucket/i.test(host), github = (host: string) => /github/i.test(host)
  return [hosts.some((h) => github(h) || !bitbucket(h)) && 'GitHub', hosts.some((h) => bitbucket(h) || !github(h)) && 'Bitbucket'].filter(Boolean).join(' or ')
}

export const plainAddress = (address: string) => address.replace(/^https:\/\//, '')

/** What is different in the folders of one project: BETA, and not Ecu/bsw/gen/BETA */
export function nameIn({ folder, project }: Configuration, repository: string): string {
  const inside = project && folder.startsWith(`${project}/`) ? folder.slice(project.length + 1) : folder
  return inside.replace(/^gen\/(?=.)/i, '') || repository
}

/** By the folder around “gen”, in the order of the list */
export function byProject(all: Configuration[]): [string, Configuration[]][] {
  const found = new Map<string, Configuration[]>()
  for (const one of all) found.set(one.project, [...(found.get(one.project) ?? []), one])
  return [...found]
}

/** What is ticked at first: what the link says, or the same as the last time, or all of it if there is only one project. */
export function firstTicks(found: Found, before: string[] = []): Set<string> {
  const folders = found.configurations.map((c) => c.folder)
  if (found.folder) return new Set(found.configurations.filter((c) => c.chosen).map((c) => c.folder))
  const again = folders.filter((f) => before.includes(f))
  if (again.length) return new Set(again)
  return new Set(byProject(found.configurations).length === 1 ? folders : [])
}

/** With the project, if the repository has several, and with the tag */
export function suggestName(found: Found, ticked: ReadonlySet<string>): string {
  const projects = byProject(found.configurations.filter((c) => ticked.has(c.folder)))
  const several = byProject(found.configurations).length > 1
  return [found.name, several && projects.length === 1 && projects[0]![0], found.tag && found.ref].filter(Boolean).join(' ')
}

/** A repository that somebody has used in this browser. The latest branch, tag or commit is first. A token is never in it. */
export interface Used { address: string; refs: string[]; folders: string[] }
const MOST = 50, MOST_REFS = 20

/** `folders`: those that were loaded. Without them, the ones from before stay. */
export function withUsed(all: Used[], { address, ref }: Pick<Found, 'address' | 'ref'>, folders?: string[]): Used[] {
  const before = all.find((u) => u.address === address)
  const refs = [ref, ...(before?.refs ?? []).filter((r) => r !== ref)].slice(0, MOST_REFS)
  return [{ address, refs, folders: folders ?? before?.folders ?? [] }, ...all.filter((u) => u !== before)].slice(0, MOST)
}
/** The entry for an address as somebody has typed it, also for the link of a folder */
export const usedOf = (all: Used[], typed: string) => {
  const text = typed.trim().replace(/\.git$/, '')
  return all.find((u) => text === u.address || text.startsWith(`${u.address}/`))
}

const key = (user: string) => `repositories ${user}` // several people can use one browser
const texts = (x: unknown): x is string[] => Array.isArray(x) && x.every((y) => typeof y === 'string')
export function readUsed(user: string): Used[] {
  try {
    const all: unknown = JSON.parse(localStorage.getItem(key(user)) ?? '[]')
    return Array.isArray(all) ? all.filter((u): u is Used => typeof u?.address === 'string' && texts(u.refs) && texts(u.folders)) : []
  } catch { return [] }
}
export function keepUsed(user: string, all: Used[]): void {
  try { localStorage.setItem(key(user), JSON.stringify(all)) } catch { /* it is typed again next time */ }
}
