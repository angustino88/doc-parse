import type { Cell, Row, Table } from './api'

/** Where a value is from: the place in the file, and what it is called there. */
export interface From { file: string; line: number; name: string; symbol: string }
export interface Value { cell: Cell; from: From[] }
/** One thing to know. It has several values only if the files say different things. */
export interface Fact { label: string; values: Value[] }
export interface Topic { title: string; facts: Fact[] }

/** The table needs the array in front of a name that several have. Below the name of the array it says nothing. */
export const ownName = (name: string, symbol = '') => (symbol && name.startsWith(`${symbol}.`) ? name.slice(symbol.length + 1) : name)

const DTC = 'DTC', EVENTS = 'Events', DEBOUNCING = 'Debouncing', CONDITIONS = 'Conditions and functions', SETTINGS = 'Settings', NAMES = 'Names and numbers'

/** For each kind of object: its topics in order, the topic of all that no rule knows, and what is shown on top. */
const PAGES: Record<string, { topics: string[]; rest: string; top: string[] }> = {
  'Overview.Events': {
    topics: [DTC, DEBOUNCING, CONDITIONS, SETTINGS, NAMES], rest: SETTINGS,
    top: ['DTC code', 'DTC', 'Event ID', 'Priority', 'Debounce method', 'Severity'],
  },
  'Overview.DTCs': {
    topics: [DTC, EVENTS, NAMES], rest: DTC,
    top: ['DTC code', 'DTC ID', 'Kind', 'Severity', 'Functional unit', 'Number of events'],
  },
}

/** The first that fits "<array> <name of the column>" says the topic and the label. Facts are shown in this order. */
const RULES: [RegExp, string, string?][] = [
  [/ DTC code$| (Dem)?DtcValue$/i, DTC, 'DTC code'],
  [/^Dem_MapEventIdToDtcId | DTC$| DTCClassRef$/i, DTC, 'DTC'],
  [/^DemConf_DemDTCClass_/, NAMES, 'DTC ID'],
  [/^Dem_Cfg_Dtc_\S* .*Kind$/i, DTC, 'Kind'],
  [/Severity$/i, DTC, 'Severity'],
  [/ (\S+\.)?(FuncUnit|FunctionalUnit)$/i, DTC, 'Functional unit'],
  [/ Number of events$/, EVENTS, 'Number of events'],
  [/ Events$/, EVENTS, 'Events'],
  [/ Deboun\w*[ _]?Method(Index)?$| (\S+\.)?DebounceMethodIndex$| Debouncing method$/i, DEBOUNCING, 'Debounce method'],
  [/DebounceParamSettingIndex$|^DEM_DEBPARAM_IDX_/i, DEBOUNCING, 'Parameter set'],
  [/ Enable conditions$/, CONDITIONS, 'Enable conditions'],
  [/EnableCondition(s|GroupIndex)$/i, CONDITIONS, 'Enable condition group'],
  [/^DEM_ENCO_/, CONDITIONS, 'Define of the enable conditions'],
  [/ Storage conditions$/, CONDITIONS, 'Storage conditions'],
  [/StorageCondition(s|GroupIndex)$/i, CONDITIONS, 'Storage condition group'],
  [/ Blocks$/, CONDITIONS, 'Blocked functions'],
  [/EventPriority$/i, SETTINGS, 'Priority'],
  [/[ .](Event)?Category$/i, SETTINGS, 'Category'],
  [/[ .](Is|Event)?Recoverable$/i, SETTINGS, 'Recoverable'],
  [/OperationCycle(Ref|Index)?$/i, SETTINGS, 'Operation cycle'],
  [/^DemConf_DemEventParameter_| Event ?ID$/i, NAMES, 'Event ID'],
  [/ EventParameter$/i, NAMES, 'Name'],
  [/UniqueId$/i, NAMES, 'Unique ID'],
  // What has no label of its own still has a topic
  [/^DEM_CFG_DEB|Debounce/i, DEBOUNCING],
  [/^Dem_Cfg_(Calib)?Dtc_|DTC/i, DTC],
]

/** Topic and label of a column. The order is the place of its rule, or after all of them. */
function placeOf(page: { topics: string[]; rest: string }, symbol: string, name: string, isCode = false) {
  const own = ownName(name, symbol).replace(/ \(\d+\)$/, '')
  const at = isCode ? 0 : RULES.findIndex(([pattern]) => pattern.test(`${symbol} ${own}`))
  const [, topic, known] = RULES[at] ?? [null, page.rest]
  // A topic that this page does not have, such as an event setting in a DTC
  return { own, order: at < 0 ? RULES.length : at, topic: page.topics.includes(topic) ? topic : page.rest, label: known ?? labelOf(own, symbol) }
}

/** What the pages call a column. */
export const labelIn = (table: string, symbol: string, name: string) => (PAGES[table] ? placeOf(PAGES[table], symbol, name).label : ownName(name, symbol))

/** What all files say about an event or a DTC, by its meaning. Null for objects that are only shown by file. */
export function topicsOf(table: Table, row: Row): { top: Fact[]; topics: Topic[] } | null {
  const page = PAGES[table.id]
  if (!page) return null
  const code = table.columns.findIndex((c) => c.name === 'DTC code' && c.group === 0)
  const found = new Map<string, Fact & { topic: string; order: number }>()
  table.columns.forEach((column, i) => {
    const cell = row.c[i]
    const group = column.group === null ? undefined : table.groups[column.group]
    if (!cell || !group) return
    const isCode = /^Dem_Cfg_CalibDtc_/.test(group.symbol) && typeof cell.v === 'number' && cell.v === row.c[code]?.v
    const { own, label, topic, order } = placeOf(page, group.symbol, column.name, isCode)
    const key = `${topic} ${label}`
    const fact = found.get(key) ?? { label, values: [], topic, order }
    found.set(key, fact)
    const known = fact.values.find((v) => same(v.cell, cell))
    const value = known ?? { cell, from: [] }
    if (!known) fact.values.push(value)
    const origin = row.o?.[column.group!]
    if (origin && !value.from.some((f) => f.file === origin[2] && f.line === origin[3])) {
      const inside = own === group.symbol ? '' : `, ${own}`
      value.from.push({ file: origin[2], line: Math.max(1, origin[3]), name: `${group.symbol}${inside}`, symbol: group.symbol })
    }
  })
  const facts = [...found.values()].sort((a, b) => a.order - b.order)
  return {
    top: page.top.flatMap((label) => facts.find((f) => f.label === label) ?? []),
    topics: page.topics.map((title) => ({ title, facts: facts.filter((f) => f.topic === title) })).filter((t) => t.facts.length > 0),
  }
}

/** The same for objects without topics: one for each place that says something about them. */
export function placesOf(table: Table, row: Row): Topic[] {
  return table.groups.map((group, g) => ({
    title: group.symbol || 'Summary',
    facts: table.columns.flatMap((column, i): Fact[] => {
      const cell = row.c[i]
      return column.group === g && cell ? [{ label: ownName(column.name, group.symbol), values: [{ cell, from: [] }] }] : []
    }),
  })).filter((topic) => topic.facts.length > 0)
}

/** If two values mean the same, also when one file has a number and the other one its name. */
export function same(a: Cell, b: Cell): boolean {
  if (a.links && b.links) return names(a) === names(b)
  // Names say more than their numbers: the DTC 2 of another project is another DTC
  if (isText(a) || isText(b) || (a.s?.length && b.s?.length)) return bare(a) === bare(b)
  const [one, two] = [a, b].map(({ v }) => (typeof v === 'boolean' ? Number(v) : v))
  return typeof one === 'number' && typeof two === 'number' ? one === two : bare(a) === bare(b)
}
const isText = (cell: Cell) => cell.t === 'text'
const names = (cell: Cell) => cell.links!.map(([name]) => name).sort().join()
const bare = ({ r }: Cell) => r.replace(/^DemConf_[A-Za-z]+_/, '').toUpperCase()

type Has = (symbol: string) => boolean

/** One line of a comparison: what the one and the other object say. */
export interface Pair { label: string; a: Value[]; b: Value[]; same: boolean }

/** `hasA` and `hasB` say if a side has an array at all: what only the other one can say is no difference. */
export function pairs(a: Topic[], b: Topic[], hasA: Has = () => true, hasB: Has = () => true): { title: string; pairs: Pair[] }[] {
  const both = (one: string[], two: string[]) => [...one, ...two.filter((text) => !one.includes(text))]
  return both(a.map((t) => t.title), b.map((t) => t.title)).map((title) => {
    const [one, two] = [a, b].map((topics) => topics.find((t) => t.title === title)?.facts ?? []) as [Fact[], Fact[]]
    return {
      title,
      pairs: both(one.map((f) => f.label), two.map((f) => f.label)).map((label) => {
        const [x, y] = [one, two].map((facts) => facts.find((f) => f.label === label)?.values ?? []) as [Value[], Value[]]
        const inside = (some: Value[], all: Value[], has: Has) => some.every((v) => all.some((w) => same(v.cell, w.cell)) || (v.from.length > 0 && !v.from.some((f) => has(f.symbol))))
        return { label, a: x, b: y, same: x.length > 0 && y.length > 0 && inside(x, y, hasB) && inside(y, x, hasA) }
      }),
    }
  })
}

/** Words for a name of the code: "data4.DebounceBehavior" is "Debounce behavior". */
export function labelOf(name: string, symbol: string): string {
  const last = name.slice(name.lastIndexOf('.') + 1)
  if (/^(data\d*|value|\[\d+\]|)$/i.test(last)) return `${symbol} ${name}`.trim() // no words in it
  const words = last
    .replace(/_+/g, ' ')
    .replace(/([a-z\d])([A-Z])/g, '$1 $2')
    .replace(/([A-Z])([A-Z][a-z])/g, '$1 $2')
    .trim().split(/ +/)
  const loud = last === last.toUpperCase() && last.length > 3 // FAIL, JUMP_UP
  const text = words.map((w) => (/^ids?$/i.test(w) ? w.replace(/id/i, 'ID') : !loud && w.length > 1 && w === w.toUpperCase() ? w : w.toLowerCase())).join(' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}
