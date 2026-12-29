import { describe, expect, it } from 'vitest'
import { type ArxmlColumn, foldersOf, linesOf, placesIn, shownValue } from './arxml'

const column = (more: Partial<ArxmlColumn>): ArxmlColumn => ({ name: 'A', type: '', reference: false, many: false, choices: [], used: true, release: '', ...more })

describe('values', () => {
  it('has one value in each line', () => {
    expect(linesOf(' 1 \r\n\n2')).toEqual(['1', '2'])
    expect(linesOf('  ')).toEqual([])
  })
  it('shows only the end of a reference', () => {
    expect(shownValue(column({ reference: true }), ['/Demo/Com/A', '/Demo/Com/B'])).toBe('A, B')
    expect(shownValue(column({}), ['/a/b'])).toBe('/a/b')
    expect(shownValue(column({}), undefined)).toBe('')
  })
})

describe('folders', () => {
  it('offers those that keep files apart', () => {
    expect(foldersOf(['x/cfg/A/Com.arxml', 'x/cfg/B/Com.arxml'])).toEqual(['x/cfg/A', 'x/cfg/B'])
    expect(foldersOf(['x/cfg/Com.arxml'])).toEqual([])
  })
  it('finds a file with and without the name of the folder', () => {
    expect(placesIn('Demo', 'Demo/cfg/a.arxml')).toEqual([['cfg', 'a.arxml'], ['Demo', 'cfg', 'a.arxml']])
    expect(placesIn('clone', 'Demo/cfg/a.arxml')).toEqual([['Demo', 'cfg', 'a.arxml']])
  })
})
