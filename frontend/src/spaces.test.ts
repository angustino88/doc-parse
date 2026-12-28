import { expect, it } from 'vitest'
import type { Project, Workspace } from './api'
import { parse } from './route'
import { currentOf, EVERYONE, inSpace, joinAddress, placeAddress, readPlace } from './spaces'

const space = (id: string) => ({ id, name: id }) as Workspace
const project = (workspace: string | null) => ({ workspace }) as Project
const all = [space('first'), space('team')]

it('reads and writes the address of a workspace and of a link for others', () => {
  const id = 'a'.repeat(32), key = 'b'.repeat(32)
  expect(readPlace(placeAddress(id))).toEqual({ space: id, join: null })
  expect(readPlace(joinAddress({ id, link_key: key }))).toEqual({ space: id, join: key })
  expect(readPlace(placeAddress(EVERYONE))?.space).toBe(EVERYONE)
  for (const hash of ['', '#/', '#/w/', '#/w/x', `#/w/${id}/x/${key}`, '#/0123456789abcdef/beta']) expect(readPlace(hash)).toBeNull()
  expect(parse('#/0123456789abcdef-2').project).toBe('0123456789abcdef-2')
})

it('shows the chosen workspace, or the first one when it is gone', () => {
  expect(currentOf(all, 'team')).toBe(all[1])
  expect(currentOf(all, '')).toBe(all[0])
  expect(currentOf(all, 'of the person before')).toBe(all[0])
  expect(currentOf(all, EVERYONE)).toBe(EVERYONE)
})

it('keeps the projects of the workspaces apart', () => {
  const projects = [project('first'), project('team'), project(null)]
  expect(projects.filter((p) => inSpace(p, all[1]!, all))).toEqual([projects[1]])
  expect(projects.filter((p) => inSpace(p, EVERYONE, all))).toEqual([projects[2]])
  const known = project('of others') // to an administrator
  expect(inSpace(known, EVERYONE, all)).toBe(true)
  expect(inSpace(known, EVERYONE, [...all, space('of others')])).toBe(false)
})
