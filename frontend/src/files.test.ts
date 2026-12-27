import { describe, expect, it } from 'vitest'
import { batches, choose, isUseful, nameOf, type Picked } from './files'

const file = (path: string, size = 1): Picked => ({ path, file: { size } as File })

describe('files', () => {
  it('sends only what the reader needs', () => {
    expect(['a/gen/x/CanIf_PBcfg.C', 'Dem_DDL.csv', 'a/b.arxml'].every(isUseful)).toBe(true)
    expect(['a/.git/x.c', 'a/tool.exe', 'node_modules/a/x.h', '.c', 'a/c'].some(isUseful)).toBe(false)
  })
  it('takes an archive only when it was chosen itself', () => {
    expect(choose([file('code.zip'), file('top/old.zip'), file('top/a.c')]).map((f) => f.path)).toEqual(['code.zip', 'top/a.c'])
  })
  it('sends large files alone and small ones together', () => {
    const sizes = [1, 1, 30_000_000, 1, 1]
    expect(batches(sizes.map((s, i) => file(`${i}.c`, s))).map((b) => b.length)).toEqual([2, 1, 2])
    expect(batches(Array.from({ length: 700 }, (_, i) => file(`${i}.c`))).map((b) => b.length)).toEqual([300, 300, 100])
    expect(batches([])).toEqual([])
  })
  it('names a project after what was chosen', () => {
    expect(nameOf([file('Demo/a.c'), file('Demo/b/c.c')])).toBe('Demo')
    expect(nameOf([file('source.tar.gz')])).toBe('source')
    expect(nameOf([file('a.c'), file('b.c')])).toBe('Files')
  })
})
