import { expect, test } from 'vitest'
import type { Cell, Origin, Table } from './api'
import { labelIn, labelOf, pairs, same, topicsOf } from './topics'

const number = (v: number, r = String(v)): Cell => ({ r, v, t: 'int' })
const text = (r: string): Cell => ({ r, v: r, t: 'text' })

/** groups: symbol, line, and the columns with their cells */
function object(id: string, groups: [string, number, Record<string, Cell | null>][]) {
  const table = {
    id, groups: groups.map(([symbol]) => ({ title: 'a.c', symbol, how: '', own: true })),
    columns: groups.flatMap(([, , cells], group) => Object.keys(cells).map((name) => ({ name, source: 'struct', note: '', group }))),
  } as unknown as Table
  const o = groups.map(([, line]): Origin | null => (line ? [null, null, 'gen/a.c', line] : null))
  return topicsOf(table, { p: 0, i: 1, n: 'X', l: 0, c: groups.flatMap(([, , cells]) => Object.values(cells)), o })!
}
const facts = (found: ReturnType<typeof object>) =>
  found.topics.map((t) => [t.title, ...t.facts.map((f) => `${f.label}: ${f.values.map((v) => `${v.cell.r} (${v.from.map((p) => p.line)})`).join(' / ')}`)])

test('puts together what several files say about an event', () => {
  const found = object('Overview.Events', [
    ['', 0, { 'Event ID': number(2), DTC: text('DTC_A'), 'DTC code': number(0x511111, '0x511111') }],
    ['Dem_EvtParam_32', 7, { 'data2.EventPriority': number(1), 'data4.IsRecoverable': { r: 'DEM_RECOVERABLE', v: 1, t: 'symbol' }, 'data4.DebounceBehavior': number(1), 'data5.Special': number(3) }],
    ['Dem_MapEventIdToDtcId', 8, { Dem_MapEventIdToDtcId: { r: 'DemConf_DemDTCClass_DTC_A', v: 2, t: 'symbol' } }],
    ['DEM_CFG_DEBCOUNTERCLASS_PARAMSETS', 9, { FAIL: number(5), JUMP_UP: null }],
    ['Dem_DDL', 10, { EventId: number(2), DTCClassRef: text('DTC_A'), DemDtcValue: number(0x511111, '0x511111'), Recoverable: { r: 'true', v: true, t: 'bool' } }],
  ])
  expect(facts(found)).toEqual([
    ['DTC', 'DTC code: 0x511111 (10)', 'DTC: DTC_A (8,10)'],
    ['Debouncing', 'Debounce behavior: 1 (7)', 'Fail: 5 (9)'],
    ['Settings', 'Priority: 1 (7)', 'Recoverable: DEM_RECOVERABLE (7,10)', 'Special: 3 (7)'],
    ['Names and numbers', 'Event ID: 2 (10)'],
  ])
  expect(found.top.map((f) => f.label)).toEqual(['DTC code', 'DTC', 'Event ID', 'Priority'])
})

test('shows both values if the files say different things', () => {
  const found = object('Overview.Events', [
    ['', 0, { 'Event ID': number(2) }],
    ['Dem_DDL', 10, { EventId: number(3) }],
  ])
  expect(facts(found)).toEqual([['Names and numbers', 'Event ID: 2 () / 3 (10)']])
})

test('only calls a number the code of the DTC if it is this code', () => {
  const found = object('Overview.DTCs', [
    ['', 0, { 'DTC code': number(9) }],
    ['Dem_Cfg_CalibDtc_32', 4, { data0: number(1), data1: number(9) }],
  ])
  expect(facts(found)).toEqual([['DTC', 'DTC code: 9 (4)', 'Dem_Cfg_CalibDtc_32 data0: 1 (4)']])
})

test('other objects have no topics', () => {
  expect(object('Overview.Signals', [['', 0, { Direction: text('sent') }]])).toBeNull()
})

test('makes words of names', () => {
  expect(labelOf('data2.EventUserDefinedDTCOrigin', 'X')).toBe('Event user defined DTC origin')
  expect(labelOf('SUSPICIOUS_THRESHOLD', 'X')).toBe('Suspicious threshold')
  expect(labelOf('RbaUniqueId', 'X')).toBe('Rba unique ID')
  expect(labelOf('data1', 'Dem_X')).toBe('Dem_X data1')
})

test('compares what values mean', () => {
  const name = (r: string, v: number): Cell => ({ r, v, t: 'symbol', s: [r] })
  expect(same(name('DemConf_DemDTCClass_DTC_A', 2), text('DTC_A'))).toBe(true)
  expect(same(name('DEM_RECOVERABLE', 1), { r: 'true', v: true, t: 'bool' })).toBe(true)
  expect(same(number(16, '0x10u'), number(16))).toBe(true)
  expect(same(name('DTC_A', 2), name('DTC_B', 2))).toBe(false)
  const list = (...all: string[]): Cell => ({ r: all.join(), t: 'list', links: all.map((n) => [n, null, 0]) })
  expect(same(list('a', 'b'), list('b', 'a'))).toBe(true)
})

test('puts two objects next to each other', () => {
  const one = [{ title: 'Settings', facts: [{ label: 'Priority', values: [{ cell: number(1), from: [] }] }, { label: 'Category', values: [{ cell: number(0), from: [] }] }] }]
  const two = [{ title: 'Settings', facts: [{ label: 'Priority', values: [{ cell: number(3), from: [] }] }, { label: 'Category', values: [{ cell: number(0), from: [] }] }] }, { title: 'DTC', facts: [{ label: 'Kind', values: [{ cell: number(2), from: [] }] }] }]
  expect(pairs(one, two).map((t) => [t.title, ...t.pairs.map((p) => `${p.label} ${p.a.length}${p.b.length} ${p.same}`)])).toEqual([
    ['Settings', 'Priority 11 false', 'Category 11 true'], ['DTC', 'Kind 01 false'],
  ])
})

test('a report that only one side has makes no difference', () => {
  const from = (symbol: string) => [{ file: 'a', line: 1, name: symbol, symbol }]
  const topic = (...values: { cell: Cell; from: ReturnType<typeof from> }[]) => [{ title: 'T', facts: [{ label: 'Method', values }] }]
  const code = { cell: text('ARTIME'), from: from('Dem') }
  const one = topic(code, { cell: text('TIME'), from: from('Report') })
  const result = (has: boolean) => pairs(one, topic(code), () => true, (symbol) => has || symbol !== 'Report')[0]!.pairs[0]!.same
  expect([result(true), result(false)]).toEqual([false, true])
})

test('calls a column the same everywhere', () => {
  expect(labelIn('Overview.Events', 'Dem_EvtParam_32', 'data2.EventPriority')).toBe('Priority')
  expect(labelIn('Overview.Signals', 'Com_X', 'Com_X.size')).toBe('size')
})
