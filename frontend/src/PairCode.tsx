import { useQuery } from '@tanstack/react-query'
import { call, type ObjectCode, search } from './api'
import { Hunk, Layout, useChoice } from './Files'
import { Loading } from './Muncher'
import { Breakable, ErrorText, fileName, plural } from './ui'
import type { Place } from './VariantPage'

export interface CodeSide { name: string; show: (place: Place) => void }
interface Props {
  project: string
  query: Record<string, string | number | undefined>
  one: CodeSide
  two: CodeSide
  all: boolean
  whole?: (id: string) => string // the address of the whole file, compared
}

/** The lines of the source that the two objects are from, next to each other. */
export function PairCode({ project, query, one, two, all, whole }: Props) {
  const [split, setSplit] = useChoice('pair-split', true)
  const found = useQuery({
    queryKey: ['compare', project, query, 'code'],
    queryFn: () => call<ObjectCode[]>(`/projects/${project}/compare/code${search(query)}`),
    staleTime: Infinity,
  })
  const parts = found.data ?? []
  const shown = parts.filter((part) => all || !part.same)
  const same = parts.length - parts.filter((part) => !part.same).length
  return (
    <section className="pair-code" aria-label="Code">
      <div className="tools">
        <h2>Code</h2>
        {same > 0 && !all && <span className="muted small">{plural(same, 'more place')} {same === 1 ? 'has' : 'have'} the same code</span>}
        <span className="spacer" />
        {shown.length > 0 && <Layout split={split} onChange={setSplit} />}
      </div>
      <ErrorText error={found.error} />
      {found.isPending && <Loading small text="Reading the code" />}
      {found.data && !shown.length && <p className="muted">{parts.length ? 'The code is the same in both.' : 'These objects are not from one place in the code.'}</p>}
      {shown.map((part) => (
        <section key={part.symbol} className="diff" aria-label={part.symbol}>
          <header className="tools">
            <h3 className="wrap"><Breakable text={part.symbol} /></h3>
            {part.same && <span className="muted small">the same</span>}
            <span className="spacer" />
            {whole && part.id && !part.same && <a className="small" href={whole(part.id)}>Compare the whole file</a>}
          </header>
          <div className={`diff-places small${split ? ' two' : ''}`}>
            {([[part.a, one], [part.b, two]] as const).map(([place, side], i) => (
              <span key={i}>{side.name && <strong>{side.name} </strong>}{place ? <button className="link" title={place.file} onClick={() => side.show(place)}>{fileName(place.file)}:{place.line}</button> : <span className="muted">not there</span>}</span>
            ))}
          </div>
          <div className={`diff-code${split ? ' two' : ''}`}><Hunk lines={part.lines} file={(part.a ?? part.b)!.file} split={split} /></div>
        </section>
      ))}
    </section>
  )
}
