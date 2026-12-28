import { describe, expect, it } from 'vitest'
import type { Project } from './api'
import { familyOf, inOrder, isBefore } from './Other'

const now = { id: 'a', number: 3 } as Project
const version = (number: number, of = 'a') => ({ id: `${of}-${number}`, of, number }) as Project

describe('versions', () => {
  it('knows which one is earlier', () => {
    expect(isBefore(version(2), now)).toBe(true)
    expect(isBefore(version(1), version(2))).toBe(true)
    expect(isBefore(now, version(2))).toBe(false)
    expect(isBefore(version(2), version(1))).toBe(false)
    expect(isBefore(version(9), version(10))).toBe(true)
  })
  it('says nothing about other projects', () => {
    expect(isBefore(version(1, 'b'), now)).toBe(false)
    expect(isBefore(now, now)).toBe(false)
    expect(isBefore(undefined, now)).toBe(false)
    expect([familyOf(now), familyOf(version(1))]).toEqual(['a', 'a'])
  })
  it('puts the earlier one first', () => {
    expect(inOrder(true, 'now', 'before')).toEqual(['before', 'now'])
    expect(inOrder(false, 'now', 'other')).toEqual(['now', 'other'])
  })
})
