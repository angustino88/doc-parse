import { describe, expect, it } from 'vitest'
import { byProject, type Configuration, firstTicks, type Found, nameIn, services, suggestName, type Used, usedOf, withUsed } from './repositories'

const configuration = (project: string, name: string, chosen = false): Configuration => ({ folder: `${project}/gen/${name}`, project, files: 1, boards: [], chosen })
const found = (configurations: Configuration[], more: Partial<Found> = {}): Found => ({ address: 'https://github.com/a/b', name: 'b', ref: 'main', commit: 'c'.repeat(40), tag: false, folder: '', configurations, modules: [], ...more })
const one = found([configuration('ecu', 'A'), configuration('ecu', 'B')])
const two = found([...one.configurations, configuration('two', 'A')])

describe('repositories', () => {
  it('names the servers', () => {
    expect(services(['github.com', 'bitbucket.org'])).toBe('GitHub or Bitbucket')
    expect(services(['github.com', 'github.example.com'])).toBe('GitHub')
    expect(services(['bitbucket.example.com'])).toBe('Bitbucket')
    expect(services(['git.example.com'])).toBe('GitHub or Bitbucket')
  })
  it('shows the configurations by project', () => {
    expect(byProject(two.configurations).map(([name, all]) => [name, all.length])).toEqual([['ecu', 2], ['two', 1]])
    const name = (folder: string, project: string) => nameIn({ folder, project, files: 1, boards: [], chosen: false }, 'b')
    expect([name('ecu/gen/A', 'ecu'), name('gen/A', ''), name('ecu/gen', 'ecu'), name('old/out', ''), name('', '')]).toEqual(['A', 'A', 'gen', 'old/out', 'b'])
  })
  it('ticks what somebody probably wants', () => {
    expect([...firstTicks(one)]).toEqual(['ecu/gen/A', 'ecu/gen/B'])
    expect([...firstTicks(two)]).toEqual([])
    expect([...firstTicks(two, ['two/gen/A', 'gone'])]).toEqual(['two/gen/A'])
    const link = found([configuration('ecu', 'A'), configuration('two', 'A', true)], { folder: 'two' })
    expect([...firstTicks(link, ['ecu/gen/A'])]).toEqual(['two/gen/A'])
    expect([...firstTicks({ ...one, folder: 'doc' })]).toEqual([])
  })
  it('suggests a name', () => {
    expect(suggestName(one, firstTicks(one))).toBe('b')
    expect(suggestName({ ...one, tag: true, ref: 'v1' }, firstTicks(one))).toBe('b v1')
    expect(suggestName(two, new Set(['two/gen/A']))).toBe('b two')
    expect(suggestName(two, new Set(['two/gen/A', 'ecu/gen/A']))).toBe('b')
  })
  it('remembers what was used, the latest first', () => {
    let all: Used[] = withUsed([], one, ['ecu/gen/A'])
    all = withUsed(all, { address: 'https://github.com/a/bc', ref: 'main' })
    all = withUsed(all, { ...one, ref: 'v1' })
    expect(all).toEqual([{ address: one.address, refs: ['v1', 'main'], folders: ['ecu/gen/A'] }, { address: 'https://github.com/a/bc', refs: ['main'], folders: [] }])
    expect(usedOf(all, ' https://github.com/a/b.git ')?.address).toBe(one.address)
    expect(usedOf(all, 'https://github.com/a/bc/tree/main/x')?.address).toBe('https://github.com/a/bc')
    expect(usedOf(all, 'https://github.com/a')).toBeUndefined()
    for (let i = 0; i < 60; i++) all = withUsed(all, { address: `https://github.com/a/${i}`, ref: 'main' })
    expect([all.length, all[0]!.address]).toEqual([50, 'https://github.com/a/59'])
  })
})
