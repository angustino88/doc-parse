import { useQuery } from '@tanstack/react-query'
import { call, search } from './api'
import { Dialog, ErrorText, fileName } from './ui'

/** The place in the code, to compare what was read with what is there. */
export function Source({ path, place, onClose }: { path: string; place: { file: string; line: number }; onClose: () => void }) {
  const found = useQuery({
    queryKey: [path, 'source', place.file, place.line],
    queryFn: () => call<{ first: number; lines: string[] }>(`${path}/source${search({ file: place.file, line: place.line })}`),
    staleTime: Infinity,
  })
  return (
    <Dialog wide title={`${fileName(place.file)}, line ${place.line}`} onClose={onClose}>
      <p className="muted small">{place.file}</p>
      <ErrorText error={found.error} />
      {found.data && (
        <pre className="code">{found.data.lines.map((text, i) => {
          const line = found.data.first + i
          return <div key={line} className={line === place.line ? 'here' : ''}><span className="line-number">{line}</span>{text || ' '}</div>
        })}</pre>
      )}
    </Dialog>
  )
}
