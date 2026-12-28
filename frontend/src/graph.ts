import { Graph, layout } from '@dagrejs/dagre'
import type { Neighbour, Neighbours, Table, Thing } from './api'
import { number, plural } from './format'

/** A node by the place of its row. The number is first, because an array can have any name. */
export const keyOf = ({ table, row }: { table: string; row: number }) => `${row}@${table}`
export function placeOf(key: string): { table: string; row: number } | null {
  const found = /^(\d+)@(.+)$/.exec(key)
  return found && { table: found[2]!, row: Number(found[1]) }
}

const ONE: Record<string, string> = {
  Events: 'Event', DTCs: 'DTC', Functions: 'Function', CAN_receive: 'Received CAN message', CAN_send: 'Sent CAN message',
  Signals: 'Signal', NVRAM_blocks: 'NVRAM block', Inhibitions: 'Inhibition',
}
/** What one row of a table is called. */
export const kindOf = (id: string, tables: Table[]) => {
  const symbol = tables.find((t) => t.id === id)?.symbol ?? id
  return (id.startsWith('Overview.') && ONE[symbol]) || symbol
}

/** "3 Events", but "3 in CanIf_TxPduGen_a": the name of an array has no plural. */
export const countOf = (count: number, id: string, tables: Table[]) => (id.startsWith('Overview.') ? plural(count, kindOf(id, tables)) : `${number(count)} in ${kindOf(id, tables)}`)

export interface GraphNode { key: string; name: string; thing?: Thing; others: number; open: boolean; /** Stands for the rest of a long list */ rest?: { group: string; count: number; table: string } }
export interface GraphEdge { from: string; to: string; label: string; /** How thick the line is */ thick?: number; /** Part of the way between two objects */ way?: boolean }
export const FEW = 8

export const nameOf = (l: { name: string; index: number }) => l.name || `No. ${l.index}`

const groupOf = (l: Neighbour) => `${l.table} ${l.label} ${l.away}`
export function groups(links: Neighbour[]): Map<string, Neighbour[]> {
  const found = new Map<string, Neighbour[]>()
  for (const link of links) found.set(groupOf(link), [...(found.get(groupOf(link)) ?? []), link])
  return found
}

/**
 * What to draw: the first object, and around each open one its neighbours. Of a long list only the first few are there,
 * or as many as `more` says, because a function that is blocked by 200 events would hide all else.
 * With a way to another object, that is there first, and only what somebody opens is around it.
 */
export function drawn(focus: string, open: Set<string>, answers: Map<string, Neighbours>, more: Record<string, number>, hidden: Set<string>, way: Neighbour[] = []): { nodes: GraphNode[]; edges: GraphEdge[] } {
  const nodes = new Map<string, GraphNode>()
  const isOpen = (key: string) => (key === focus && !way.length) || open.has(key)
  const answer = answers.get(focus)
  if (!answer) return { nodes: [], edges: [] }
  nodes.set(focus, { key: focus, name: nameOf(answer.node), thing: answer.node, others: answer.total - (way.length ? 1 : 0), open: isOpen(focus) })
  // The step after it is not one that is still to be shown
  way.forEach((step, i) => nodes.set(keyOf(step), { key: keyOf(step), name: nameOf(step), thing: step, others: step.others - (i < way.length - 1 ? 1 : 0), open: isOpen(keyOf(step)) }))
  const rests: { of: string; group: string; links: Neighbour[] }[] = []
  for (const queue = [...nodes.keys()].filter(isOpen); queue.length;) {
    const key = queue.shift()!
    for (const [group, links] of groups(answers.get(key)?.links.filter((l) => !hidden.has(l.table)) ?? [])) {
      const id = `${key} ${group}`
      const limit = more[id] ?? FEW
      // One more takes no more room than to say that there is one more
      const some = links.length <= limit + 1 ? links : links.filter((l, i) => i < limit || open.has(keyOf(l)))
      if (some.length < links.length) rests.push({ of: key, group: id, links })
      for (const link of some) {
        const to = keyOf(link)
        if (nodes.has(to)) continue
        nodes.set(to, { key: to, name: nameOf(link), thing: link, others: link.others, open: isOpen(to) })
        if (isOpen(to)) queue.push(to)
      }
    }
  }
  const edges = new Map<string, GraphEdge>()
  const join = (key: string, other: string, link: Neighbour) => {
    const [from, to] = link.away ? [key, other] : [other, key]
    if (!edges.has(`${from} ${to}`) && !edges.has(`${to} ${from}`)) edges.set(`${from} ${to}`, { from, to, label: link.label })
  }
  way.forEach((step, i) => {
    const [a, b] = [i ? keyOf(way[i - 1]!) : focus, keyOf(step)]
    const [from, to] = step.away ? [a, b] : [b, a]
    edges.set(`${from} ${to}`, { from, to, label: step.label, way: true })
  })
  for (const key of [...nodes.keys()]) {
    if (isOpen(key)) for (const link of answers.get(key)?.links ?? []) if (nodes.has(keyOf(link))) join(key, keyOf(link), link)
  }
  for (const { of, group, links } of rests) {
    const count = links.filter((l) => !nodes.has(keyOf(l))).length
    if (!count) continue
    const key = `more ${group}`
    nodes.set(key, { key, name: '', others: 0, open: false, rest: { group, count, table: links[0]!.table } })
    join(of, key, links[0]!)
  }
  return { nodes: [...nodes.values()], edges: [...edges.values()] }
}

export interface Size { width: number; height: number }
export interface Placed { x: number; y: number; width: number; height: number }
export interface Drawing { width: number; height: number; places: Map<string, Placed>; lines: Line[] }
export interface Line extends GraphEdge { path: string; middle: { x: number; y: number } }

/** From left to right, the way that the arrows go. x and y are the left and upper edge. */
export function arrange(nodes: (Size & { key: string })[], edges: GraphEdge[]): Drawing {
  const graph = new Graph()
  graph.setGraph({ rankdir: 'LR', nodesep: 12, ranksep: 110, edgesep: 8, marginx: 20, marginy: 20 })
  graph.setDefaultEdgeLabel(() => ({}))
  for (const { key, width, height } of nodes) graph.setNode(key, { width, height })
  for (const { from, to } of edges) graph.setEdge(from, to, {})
  layout(graph)
  const { width: all = 0, height: high = 0 } = graph.graph() as Partial<Size>
  // Of two drawings that are as good, it takes any: also the one with the first of a list at the bottom
  const centers = nodes.map(({ key }) => graph.node(key) as Placed)
  const wrong = centers.reduce((sum, a, i) => sum + centers.slice(i + 1).reduce((n, b) => n + (a.x === b.x ? Math.sign(a.y - b.y) : 0), 0), 0) > 0
  const down = (y: number) => (wrong ? high - y : y)
  const places = new Map(nodes.map(({ key, width, height }, i) => {
    const { x, y } = centers[i]!
    return [key, { x: x - width / 2, y: down(y) - height / 2, width, height }]
  }))
  const pairs = new Set(edges.map(({ from, to }) => `${from} ${to}`))
  const lines = edges.map((edge) => {
    const [a, b] = [places.get(edge.from)!, places.get(edge.to)!]
    const inner = (graph.edge(edge.from, edge.to) as { points: { x: number; y: number }[] }).points.slice(1, -1).map(({ x, y }) => ({ x, y: down(y) }))
    // Out of the right side and into the left one. In a circle, one arrow has to go back
    const back = a.x > b.x
    // Two that point to each other have two lines, side by side
    const beside = pairs.has(`${edge.to} ${edge.from}`) ? (back ? 11 : -11) : 0
    const start = { x: back ? a.x : a.x + a.width, y: a.y + a.height / 2 + beside }
    const end = { x: back ? b.x + b.width : b.x, y: b.y + b.height / 2 + beside }
    const points = [start, ...(inner.length > 1 && !beside ? inner : []), end]
    let path = `M${start.x} ${start.y}`
    for (let i = 1; i < points.length; i++) {
      const [p, q] = [points[i - 1]!, points[i]!]
      const half = (p.x + q.x) / 2
      path += `C${half} ${p.y} ${half} ${q.y} ${q.x} ${q.y}`
    }
    const at = Math.floor((points.length - 1) / 2)
    const [p, q] = [points[at]!, points[at + 1]!]
    return { ...edge, path, middle: { x: (p.x + q.x) / 2, y: (p.y + q.y) / 2 } }
  })
  return { width: all, height: high, places, lines }
}

/** Long names get a second line instead of an end that nobody can read. */
export function sizeOf(name: string, kind = ''): Size {
  const room = Math.min(260, Math.max(80, name.length * 7, kind.length * 6))
  const lines = name.length * 7 <= room ? 1 : Math.ceil((name.length * 7.6) / room)
  return { width: room + 62, height: 34 + 18 * lines }
}
