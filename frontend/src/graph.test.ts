import { expect, it } from 'vitest'
import type { Neighbour, Neighbours } from './api'
import { arrange, drawn, FEW, keyOf, placeOf, sizeOf } from './graph'
import { wrapped } from './picture'

const link = (table: string, row: number, label: string, away: boolean, others = 0): Neighbour => ({ table, row, name: `${table}${row}`, index: row, label, away, others })
const answer = (table: string, row: number, links: Neighbour[]): [string, Neighbours] => [`${row}@${table}`, { node: { table, row, name: `${table}${row}`, index: row }, links, total: links.length }]
const none = new Set<string>()

it('finds the row of a node again, whatever the array is called', () => {
  expect(placeOf(keyOf({ table: 'Dem.a@b', row: 12 }))).toEqual({ table: 'Dem.a@b', row: 12 })
  expect([placeOf('x'), placeOf('')]).toEqual([null, null])
})
it('draws the neighbours, and one arrow for what both ends say', () => {
  const answers = new Map([
    answer('E', 1, [link('D', 1, 'sets', true, 1), link('F', 1, 'blocks', true)]),
    answer('D', 1, [link('E', 1, 'sets', false), link('E', 2, 'sets', false)]),
  ])
  const closed = drawn('1@E', none, answers, {}, none)
  expect(closed.nodes.map((n) => n.key)).toEqual(['1@E', '1@D', '1@F'])
  const open = drawn('1@E', new Set(['1@D']), answers, {}, none)
  expect(open.nodes.map((n) => n.key)).toEqual(['1@E', '1@D', '1@F', '2@E'])
  expect(open.edges).toEqual([
    { from: '1@E', to: '1@D', label: 'sets' }, { from: '1@E', to: '1@F', label: 'blocks' }, { from: '2@E', to: '1@D', label: 'sets' },
  ])
  // What is open but not connected any more is not there
  expect(drawn('1@E', new Set(['1@D']), answers, {}, new Set(['D'])).nodes.map((n) => n.key)).toEqual(['1@E', '1@F'])
})
it('shows the first of a long list, and one that is open in any case', () => {
  const answers = new Map([answer('F', 1, Array.from({ length: 30 }, (_, i) => link('E', i, 'blocks', false)))])
  const { nodes, edges } = drawn('1@F', new Set(['25@E']), answers, {}, none)
  expect(nodes).toHaveLength(1 + FEW + 1 + 1)
  const rest = nodes.at(-1)!.rest!
  expect(rest.count).toBe(30 - FEW - 1)
  expect(edges.at(-1)).toEqual({ from: nodes.at(-1)!.key, to: '1@F', label: 'blocks' })
  expect(drawn('1@F', none, answers, { [rest.group]: 30 }, none).nodes).toHaveLength(31)
})
it('makes room for a long name, and for the name of its table', () => {
  expect(sizeOf('Short').height).toBe(52)
  expect(sizeOf('No. 0', 'CanSM_Network_Config_acst').width).toBeGreaterThan(sizeOf('No. 0').width)
  expect(sizeOf('A_very_long_name_of_an_event_that_does_not_fit_in_one_line').height).toBe(70)
})
it('puts nodes next to each other from left to right, also in a circle', () => {
  const nodes = ['a', 'b', 'c', 'alone'].map((key) => ({ key, ...sizeOf(key) }))
  const { places, lines, width } = arrange(nodes, [{ from: 'a', to: 'b', label: '' }, { from: 'b', to: 'c', label: '' }, { from: 'c', to: 'a', label: '' }])
  const [a, b] = [places.get('a')!, places.get('b')!]
  expect(lines).toHaveLength(3)
  expect(Math.abs(a.x - b.x)).toBeGreaterThan(a.width)
  expect(places.size).toBe(4)
  expect(width).toBeGreaterThan(0)
  expect(lines.every((l) => /^M[\d.]+ [\d.]+C/.test(l.path) && !l.path.includes('NaN'))).toBe(true)
})
it('has the first of a list on top, on both sides', () => {
  const nodes = ['m', '1', '2', '3', '4', 'rest'].map((key) => ({ key, ...sizeOf(key) }))
  for (const away of [true, false]) {
    const { places } = arrange(nodes, nodes.slice(1).map(({ key }) => (away ? { from: 'm', to: key, label: '' } : { from: key, to: 'm', label: '' })))
    const heights = nodes.slice(1).map(({ key }) => places.get(key)!.y)
    expect(heights).toEqual([...heights].sort((a, b) => a - b))
  }
})
it('draws the way to another object, and around it only what somebody opens', () => {
  const answers = new Map([
    answer('D', 1, [link('E', 1, 'sets', false, 2), link('E', 2, 'sets', false)]),
    answer('E', 1, [link('D', 1, 'sets', true), link('F', 1, 'blocks', true, 3), link('F', 2, 'blocks', true)]),
  ])
  const way = [link('E', 1, 'sets', false, 2), link('F', 1, 'blocks', true, 3)]
  const { nodes, edges } = drawn('1@D', none, answers, {}, none, way)
  expect(nodes.map((n) => [n.key, n.others, n.open])).toEqual([['1@D', 1, false], ['1@E', 1, false], ['1@F', 3, false]])
  expect(edges).toEqual([{ from: '1@E', to: '1@D', label: 'sets', way: true }, { from: '1@E', to: '1@F', label: 'blocks', way: true }])
  const open = drawn('1@D', new Set(['1@E']), answers, {}, none, way)
  expect(open.nodes.map((n) => n.key)).toEqual(['1@D', '1@E', '1@F', '2@F'])
  expect(open.edges.filter((e) => e.way)).toHaveLength(2)
})
it('keeps the two lines apart when two point to each other', () => {
  const nodes = ['a', 'b'].map((key) => ({ key, ...sizeOf(key) }))
  const { lines } = arrange(nodes, [{ from: 'a', to: 'b', label: '1' }, { from: 'b', to: 'a', label: '2' }])
  expect(Math.abs(lines[0]!.middle.y - lines[1]!.middle.y)).toBe(22)
})
it('breaks a name in a picture between its words', () => {
  const widthOf = (text: string) => text.length
  expect(wrapped('DemEvent_CanBusOff', 9, widthOf)).toEqual(['DemEvent_', 'CanBusOff'])
  expect(wrapped('Averylongwordwithoutanend', 5, widthOf)).toEqual(['Averylongwordwithoutanend'])
})
