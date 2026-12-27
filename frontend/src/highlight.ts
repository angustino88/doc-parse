export type Kind = '' | 'comment' | 'text' | 'number' | 'word' | 'directive' | 'constant'
export interface Token { text: string; kind: Kind }

const WORDS = new Set('auto break case char const continue default do double else enum extern float for goto if inline int long register return short signed sizeof static struct switch typedef union unsigned void volatile while boolean TRUE FALSE NULL_PTR NULL STD_ON STD_OFF uint8 uint16 uint32 uint64 sint8 sint16 sint32 sint64 float32 float64'.split(' '))
const PARTS = /(\/\*.*?(?:\*\/|$)|\/\/.*$)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(^\s*#\s*\w+)|\b(0[xX][\da-fA-F]+[uUlL]*|\d[\d.]*[uUlLfF]*)\b|([A-Za-z_]\w*)/g

/** One line of C in parts. Each line is alone, so the middle of a comment is known by its star. */
export function tokens(line: string, file: string): Token[] {
  if (!/\.[ch]$/i.test(file)) return [{ text: line, kind: '' }]
  const middle = /^\s*\*(?=[\s*/]|$).*?(\*\/|$)/.exec(line)
  const start = middle ? middle[0].length : 0
  const found: Token[] = middle ? [{ text: middle[0], kind: 'comment' }] : []
  const add = (text: string, kind: Kind) => {
    const last = found.at(-1)
    if (last && last.kind === kind) last.text += text
    else if (text) found.push({ text, kind })
  }
  let at = start
  PARTS.lastIndex = start
  for (let match = PARTS.exec(line); match; match = PARTS.exec(line)) {
    add(line.slice(at, match.index), '')
    const [text, comment, literal, directive, digits] = match
    add(text, comment ? 'comment' : literal ? 'text' : directive ? 'directive' : digits ? 'number'
      : WORDS.has(text) ? 'word' : text.length > 2 && text === text.toUpperCase() ? 'constant' : '')
    at = match.index + text.length
  }
  add(line.slice(at), '')
  return found
}

export type Range = [from: number, to: number]
const MOST = 250_000 // words of the one line times words of the other

/** The parts of a line that are not in the other one, in whole words. Null if nearly all is different. */
export function changedParts(line: string, other: string): Range[] | null {
  const [a, b] = [line, other].map((text) => text.match(/\w+|\s+|[^\w\s]/g) ?? []) as unknown as [string[], string[]]
  let head = 0
  while (head < a.length && head < b.length && a[head] === b[head]) head++
  let tail = 0
  while (tail < a.length - head && tail < b.length - head && a[a.length - 1 - tail] === b[b.length - 1 - tail]) tail++
  const [one, two] = [a.slice(head, a.length - tail), b.slice(head, b.length - tail)]
  const kept = one.length * two.length <= MOST ? common(one, two) : one.map(() => false)
  const found: Range[] = []
  let at = a.slice(0, head).join('').length
  one.forEach((word, i) => {
    const last = found.at(-1)
    if (!kept[i]) { if (last && last[1] === at) last[1] += word.length; else found.push([at, at + word.length]) }
    at += word.length
  })
  const size = found.reduce((sum, [from, to]) => sum + to - from, 0)
  return size > line.trim().length * 0.7 ? null : found
}

/** For each word of the first list, if it is in the longest list that both have in the same order. */
function common(a: string[], b: string[]): boolean[] {
  const width = b.length + 1
  const best = new Uint32Array((a.length + 1) * width)
  for (let i = a.length - 1; i >= 0; i--) for (let j = b.length - 1; j >= 0; j--) {
    best[i * width + j] = a[i] === b[j] ? best[(i + 1) * width + j + 1]! + 1 : Math.max(best[(i + 1) * width + j]!, best[i * width + j + 1]!)
  }
  const kept = a.map(() => false)
  for (let i = 0, j = 0; i < a.length && j < b.length;) {
    if (a[i] === b[j]) { kept[i++] = true; j++ } else if (best[(i + 1) * width + j]! >= best[i * width + j + 1]!) i++
    else j++
  }
  return kept
}

/** The tokens, cut where the marked parts begin and end. */
export function marked(all: Token[], parts: Range[] | null = null): (Token & { mark: boolean })[] {
  const cuts = (parts ?? []).flat()
  const found: (Token & { mark: boolean })[] = []
  let at = 0
  for (const { text, kind } of all) {
    const end = at + text.length
    const edges = [at, ...cuts.filter((cut) => cut > at && cut < end), end]
    for (let i = 1; i < edges.length; i++) {
      const [from, to] = [edges[i - 1]!, edges[i]!]
      if (to > from) found.push({ text: text.slice(from - at, to - at), kind, mark: !!parts?.some((p) => p[0] <= from && to <= p[1]) })
    }
    at = end
  }
  return found
}
