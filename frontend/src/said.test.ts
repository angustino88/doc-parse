import { describe, expect, it } from 'vitest'
import { type Review, saidBefore, saidOf } from './said'

const review = (print: string, at: string, more: Partial<Review> = {}): Review => ({ kind: 'Overview.Events', subject: 'A', print, state: 'bad', comment: '', by: '', at, ...more })

describe('reviews', () => {
  const all = [review('1', '2026-01-01'), review('2', '2026-01-03'), review('3', '2026-01-02'), review('4', '2026-01-09', { subject: 'B' }), review('5', '2026-01-09', { kind: 'files' })]
  it('are only for the difference that somebody saw', () => {
    expect(saidOf(all, 'Overview.Events', { subject: 'A', print: '3' })?.at).toBe('2026-01-02')
    expect(saidOf(all, 'files', { subject: 'A', print: '3' })).toBeUndefined()
  })
  it('of another difference of the same object are shown as said before, the last one', () => {
    expect(saidBefore(all, 'Overview.Events', { subject: 'A', print: '9' })?.print).toBe('2')
    expect(saidBefore(all, 'Overview.Events', { subject: 'A', print: '2' })?.print).toBe('3')
    expect(saidBefore(all, 'Overview.Events', { subject: 'C', print: '9' })).toBeUndefined()
  })
})
