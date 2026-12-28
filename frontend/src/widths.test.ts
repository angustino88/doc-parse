import { expect, it } from 'vitest'
import { limited, readWidths, tooLong } from './widths'

it('keeps the widths of the columns', () => {
  expect(readWidths('{"name":300.4,".Blocked by":900}')).toEqual({ name: 300, '.Blocked by': 900 })
})
it('starts again if what is stored is of no use', () => {
  for (const stored of [null, '', '{', 'null', '[1]', '7', '{"name":"wide"}']) expect(readWidths(stored)).toEqual({})
})
it('never makes a column too narrow to get hold of it again', () => {
  expect([limited(-50), limited(120.6), limited(1e9)]).toEqual([40, 121, 3000])
  expect(readWidths('{"name":0}')).toEqual({ name: 40 })
})
it('knows without measuring when a text surely fits or not', () => {
  expect([tooLong('8', 44), tooLong('EngineSpeed_ShortToGround_1, '.repeat(20), 360)]).toEqual([false, true])
})
