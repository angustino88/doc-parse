/** Finding what somebody said about a difference. */

export type State = '' | 'ok' | 'bad'
export interface Review { kind: string; subject: string; print: string; state: State; comment: string; by: string; at: string }
/** A difference: the print is of what is different, the subject is what it is about. */
export interface Entry { subject: string; print: string }
export const WORDS: Record<State, string> = { ok: 'OK', bad: 'Not OK', '': '' }

/** What was said about exactly this difference. */
export const saidOf = (all: Review[], kind: string, { print }: Entry) => all.find((r) => r.kind === kind && r.print === print)
/** What was said last about the same thing, when it had another difference. */
export const saidBefore = (all: Review[], kind: string, { subject, print }: Entry) =>
  all.filter((r) => r.kind === kind && r.subject === subject && r.print !== print).sort((a, b) => b.at.localeCompare(a.at))[0]
