import { expect, it } from 'vitest'
import { href, parse } from './route'

it('reads what it wrote', () => {
  const address = href('p1', 'var-b', 'table', { id: 'Com.x&y', row: 3, q: '' })
  const route = parse(address)
  expect([route.project, route.variant, route.view]).toEqual(['p1', 'var-b', 'table'])
  expect([...route.query]).toEqual([['id', 'Com.x&y'], ['row', '3']])
})
it('starts at the list of projects', () => {
  expect(parse('')).toMatchObject({ project: undefined, view: 'overview' })
  expect(href()).toBe('#/')
})
