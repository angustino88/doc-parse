import { useQuery } from '@tanstack/react-query'
import { call, search, type Window } from './api'
import { CodeText } from './Code'
import { Loading } from './Muncher'
import { Dialog, ErrorText, fileName } from './ui'

/** The place in the code, to compare what was read with what is there. */
export function Source({ path, place, open, onClose }: { path: string; place: { file: string; line: number }; open: string; onClose: () => void }) {
  const found = useQuery({
    queryKey: [path, 'source', place.file, place.line],
    queryFn: () => call<Window>(`${path}/source${search({ file: place.file, line: place.line })}`),
    staleTime: Infinity,
  })
  return (
    <Dialog wide title={`${fileName(place.file)}, line ${place.line}`} onClose={onClose}>
      <div className="tools"><span className="muted small wrap">{place.file}</span><span className="spacer" /><a className="button" href={open} onClick={onClose}>Open the whole file</a></div>
      <ErrorText error={found.error} />
      {found.isPending && <Loading text="Reading the file" />}
      {found.data && (
        <pre className="code">{found.data.lines.map((text, i) => {
          const line = found.data.first + i
          return <div key={line} className={line === place.line ? 'here' : ''}><span className="line-number">{line}</span>{text ? <CodeText text={text} file={place.file} /> : ' '}</div>
        })}</pre>
      )}
    </Dialog>
  )
}
