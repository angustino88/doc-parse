import { expect, it } from 'vitest'
import { changedParts, marked, tokens } from './highlight'

const kinds = (line: string, file = 'a.c') => tokens(line, file).filter((t) => t.kind).map((t) => `${t.kind}:${t.text.trim()}`)

it('knows the parts of a line of C, and loses nothing', () => {
  expect(kinds('  { 0x51u, DEM_X }, /* Name 1 */')).toEqual(['number:0x51u', 'constant:DEM_X', 'comment:/* Name 1 */'])
  expect(kinds('#define A "/* x" // y')).toEqual(['directive:#define', 'text:"/* x"', 'comment:// y'])
  expect(kinds(' * from 2026')).toEqual(['comment:* from 2026'])
  expect(kinds('const uint8 a = *b;')).toEqual(['word:const', 'word:uint8'])
  expect(kinds('a, 12', 'a.csv')).toEqual([])
  for (const line of ['', ' */ int a;', "x = 'a' /* open", '\t#  if (1)']) expect(tokens(line, 'a.h').map((t) => t.text).join('')).toBe(line)
})
it('finds what is different in two lines', () => {
  const marks = (line: string, other: string) => marked(tokens(line, 'a.c'), changedParts(line, other)).filter((t) => t.mark).map((t) => t.text)
  expect(marks('{ (2&0xF) << 22 }', '{ (9&0xF) << 22 }')).toEqual(['2'])
  // Each of the packed values that is different, and nothing between them
  expect(marks('{ (2&0xF) << 22 + (DEM_X&0x3) << 13 }, /* A */', '{ (9&0xF) << 22 + (DEM_Y&0x3) << 13 }, /* A */')).toEqual(['2', 'DEM_X'])
  expect(changedParts('int a;', 'something else')).toBeNull()
  expect(marks('a b c d', 'a b c d e')).toEqual([])
})
