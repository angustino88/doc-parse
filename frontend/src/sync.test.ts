import { describe, expect, it } from 'vitest'
import type { Picked } from './files'
import { align, changes, type Stored } from './sync'

const file = (path: string, text: string): Picked => ({ path, file: new File([text], path) })
// The checksum of 'int a;', as the server makes it
const SUM = '68ee7ca0e099b2c45f613f363e4911edbf3f696a3569f0ca666d433db8503c90'
const stored = (path: string, text: string): Stored => ({ path, size: text.length, sha256: SUM })
const paths = (files: Picked[]) => files.map((f) => f.path)

describe('refresh', () => {
  it('sends only new files and those with another content', async () => {
    const there = [stored('a/same.c', 'int a;'), stored('a/size.c', 'int a;'), stored('a/text.c', 'int a;'), stored('a/gone.c', 'int a;')]
    const found = await changes([file('a/same.c', 'int a;'), file('a/size.c', 'int ab;'), file('a/text.c', 'int b;'), file('a/new.c', '')], there)
    expect(paths(found.send)).toEqual(['a/size.c', 'a/text.c', 'a/new.c'])
    expect(found.gone).toBe(1)
  })
  it('finds the files of an archive that was made inside of the folder', () => {
    const folder = [file('Demo/gen/a.c', ''), file('Demo/gen/new.c', '')]
    expect(align(folder, [stored('Demo/gen/a.c', '')])).toEqual({ files: folder, known: true })
    const inside = align(folder, [stored('gen/a.c', '')])
    expect([paths(inside.files), inside.known]).toEqual([['gen/a.c', 'gen/new.c'], true])
  })
  it('notices another folder', () => {
    expect(align([file('Other/x.c', '')], [stored('Demo/gen/a.c', '')]).known).toBe(false)
  })
})
