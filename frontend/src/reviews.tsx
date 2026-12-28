import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { call, search } from './api'
import { type Entry, type Review, saidBefore, saidOf, type State, WORDS } from './said'
import { message } from './ui'

interface Said { reviews: Review[]; counts: Record<string, { ok: number; bad: number }>; may_edit: boolean }

/** What everybody who can open the project says about the differences of two variants. */
export function useReviews(project: string | undefined, query: Record<string, string | undefined>) {
  const client = useQueryClient()
  const key = ['reviews', project, query]
  const address = `/projects/${project}/compare/reviews${search(query)}`
  const found = useQuery({
    queryKey: key, queryFn: () => call<Said>(address), enabled: !!project && !!query.b,
    // Several people can review at the same time
    refetchInterval: 30_000, refetchOnWindowFocus: true,
  })
  const save = useMutation({
    mutationFn: (review: Omit<Review, 'at' | 'by'>) => call<Said>(address, 'PUT', [review]),
    onMutate: () => client.cancelQueries({ queryKey: key }), // an older answer must not replace the new one
    onSuccess: (data) => client.setQueryData(key, data),
  })
  const all = found.data?.reviews ?? []
  return {
    ready: !!found.data, mayEdit: found.data?.may_edit ?? true, error: found.error, counts: found.data?.counts ?? {},
    of: (kind: string, entry: Entry) => saidOf(all, kind, entry),
    before: (kind: string, entry: Entry) => saidBefore(all, kind, entry),
    save: (kind: string, { subject, print }: Entry, state: State, comment: string) =>
      save.mutateAsync({ kind, subject, print, state, comment }),
  }
}
export type Reviews = ReturnType<typeof useReviews>

/** OK, not OK, and a comment about one difference. */
export function Verdict({ reviews, kind, entry, name, onOk }: { reviews: Reviews; kind: string; entry: Entry; name: string; onOk?: () => void }) {
  const said = reviews.of(kind, entry)
  const before = said ? undefined : reviews.before(kind, entry)
  const [writing, setWriting] = useState<State | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const state = said?.state ?? ''
  const save = async (next: State, comment: string) => {
    setBusy(true)
    setError('')
    try {
      await reviews.save(kind, entry, next, comment)
      setWriting(null)
      return true
    } catch (problem) {
      setError(message(problem))
      return false
    } finally { setBusy(false) }
  }
  if (!reviews.mayEdit) {
    return (
      <div className="verdict">
        <span className={`small ${state === 'ok' ? 'good' : state === 'bad' ? 'bad' : 'muted'}`} title="Only who can edit the workspace can review">{WORDS[state] || 'Open'}</span>
        <Comment said={said} />
        <Before said={before} />
      </div>
    )
  }
  const ok = async () => { if (await save(state === 'ok' ? '' : 'ok', said?.comment ?? '') && state !== 'ok') onOk?.() }
  return (
    <div className="verdict" role="group" aria-label={`Review of ${name}`}>
      <div className="line">
        <div className="switch">
          <button className="yes" aria-pressed={state === 'ok'} disabled={busy || !reviews.ready} onClick={() => void ok()}>OK</button>
          <button className="no" aria-pressed={state === 'bad'} disabled={busy || !reviews.ready} title="Asks for a comment"
            onClick={() => { if (state === 'bad') void save('', said?.comment ?? ''); else setWriting('bad') }}>Not OK</button>
        </div>
        {writing === null && <button className="quiet" disabled={!reviews.ready} onClick={() => setWriting(state)}>{said?.comment ? 'Edit' : 'Comment'}</button>}
      </div>
      {writing !== null ? <Write state={writing} first={said?.comment ?? ''} busy={busy} onSave={(text) => void save(writing, text)} onClose={() => setWriting(null)} />
        : <Comment said={said} />}
      {writing === null && <Before said={before} />}
      {error && <p className="error-text small" role="alert">{error}</p>}
    </div>
  )
}

function Comment({ said }: { said?: Review }) {
  if (!said?.comment && !said?.by) return null
  return <p className="small">{said.comment && <span className="said">{said.comment}</span>} {said.by && <span className="muted" title={new Date(said.at).toLocaleString()}>{said.by}</span>}</p>
}

function Before({ said }: { said?: Review }) {
  if (!said) return null
  return <p className="small muted" title={new Date(said.at).toLocaleString()}>Before it changed: {[WORDS[said.state], said.comment && `“${said.comment}”`, said.by].filter(Boolean).join(', ')}</p>
}

function Write({ state, first, busy, onSave, onClose }: { state: State; first: string; busy: boolean; onSave: (text: string) => void; onClose: () => void }) {
  const [text, setText] = useState(first)
  return (
    <form className="write" onSubmit={(e) => { e.preventDefault(); onSave(text) }}
      onKeyDown={(e) => { if (e.key === 'Escape') onClose(); if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) e.currentTarget.requestSubmit() }}>
      <textarea autoFocus rows={2} maxLength={2000} aria-label="Comment" placeholder={state === 'bad' ? 'What is wrong?' : 'Comment'} value={text} onChange={(e) => setText(e.target.value)} />
      <div className="line">
        <button className="primary" disabled={busy}>{state === 'bad' ? 'Save as not OK' : 'Save'}</button>
        <button type="button" onClick={onClose}>Cancel</button>
      </div>
    </form>
  )
}
