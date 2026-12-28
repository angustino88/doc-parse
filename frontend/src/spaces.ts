/** The workspaces: which one the first page shows, and the addresses of them. */

import { type Project, type Workspace } from './api'

/** Not a workspace: projects of others that are shared with everyone, one by one. */
export const EVERYONE = 'everyone'
const KEY = 'workspace'

export const remembered = () => { try { return localStorage.getItem(KEY) ?? '' } catch { return '' } } // it is not there in some private windows
export const remember = (id: string) => { try { localStorage.setItem(KEY, id) } catch { /* the first one is shown next time */ } }

/** `join` is the key of a link that lets people in. */
export interface Place { space: string; join: string | null }

/** `#/w/<workspace>`, or with `/join/<key>` in a link for others. */
export function readPlace(hash: string): Place | null {
  const [, space, join] = /^#\/w\/([0-9a-f]{32}|everyone)(?:\/join\/([0-9a-f]{32}))?$/.exec(hash) ?? []
  return space ? { space, join: join ?? null } : null
}
export const placeAddress = (space: string) => `#/w/${space}`
export const joinAddress = ({ id, link_key }: Pick<Workspace, 'id' | 'link_key'>) => `#/w/${id}/join/${link_key}`
/** An address of this page for others. */
export const linkTo = (hash: string) => `${location.origin}${location.pathname}${hash}`

/** The chosen one. If it is gone, or was of somebody who used this browser before: the first one. */
export const currentOf = (all: Workspace[], id: string): Workspace | typeof EVERYONE =>
  id === EVERYONE ? EVERYONE : all.find((w) => w.id === id) ?? all[0]!

/** What the list shows. An administrator also knows the workspace of a project that is only listed because everyone can open it. */
export const inSpace = (p: Project, current: Workspace | typeof EVERYONE, all: Workspace[]) =>
  current === EVERYONE ? !all.some((w) => w.id === p.workspace) : p.workspace === current.id
