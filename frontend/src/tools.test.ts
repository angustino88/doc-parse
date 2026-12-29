import { expect, it } from 'vitest'
import { ARXML, parse } from './route'
import { toolHref } from './tools'

it('opens a project in the chosen tool', () => {
  expect(parse(toolHref('code', 'p1'))).toMatchObject({ project: 'p1', variant: undefined })
  expect(parse(toolHref('code', 'p1', 'alpha')).variant).toBe('alpha')
  expect(parse(toolHref('arxml', 'p1', 'alpha')).variant).toBe(ARXML)
})
