import { useMutation } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import type { Hub } from './Arxml'
import { type ArxmlKind, give, type Plan } from './arxml'
import { ChangeList } from './ArxmlChanges'
import { Loading } from './Muncher'
import { Dialog, ErrorText, plural } from './ui'

/** A table that was changed in Excel comes back. First it shows what that would do. */
export function SheetDialog({ hub, kind, onClose }: { hub: Hub; kind: ArxmlKind; onClose: () => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [remove, setRemove] = useState(false)
  const run = useMutation({
    mutationFn: ({ file, remove, print }: { file: File; remove: boolean; print?: string }) =>
      give<Plan>(hub.project.id, 'sheet', file, { kind: kind.kind, scope: hub.scope, remove, ...(print ? { apply: true, print } : {}) }),
    onSuccess: async (plan) => { if (plan.done) { await hub.changed(); onClose() } },
  })
  const look = (file: File, remove: boolean) => { setFile(file); setRemove(remove); run.mutate({ file, remove }) }
  const plan = run.data
  const bad = !!plan?.errors?.length
  return (
    <Dialog wide title="Load a changed table" onClose={onClose}>
      <p className="muted">An Excel file from here, with one or more tables, or an Excel or CSV file of your own for <strong>{kind.name}</strong>: the first row has the names of the columns, one of them <code>Name</code>. A row with a new name makes a new container, and an empty cell deletes the value.</p>
      <div className="buttons">
        <button className={file ? '' : 'primary'} onClick={() => input.current?.click()}>{file ? 'Choose another file' : 'Choose a file'}</button>
        {file && <span className="wrap">{file.name}</span>}
        <input ref={input} type="file" hidden aria-label="Table" accept=".xlsx,.xlsm,.csv" onChange={(e) => { const chosen = e.target.files?.[0]; e.target.value = ''; if (chosen) look(chosen, remove) }} />
      </div>
      {file && <label className="check"><input type="checkbox" checked={remove} disabled={run.isPending} onChange={(e) => look(file, e.target.checked)} />Delete the containers that are not in the file</label>}
      {run.isPending && <Loading small text="Reading the table" />}
      <ErrorText error={run.error} />
      {plan && !run.isPending && !plan.done && (
        <>
          {bad && <div className="access-requests"><p><strong>Nothing can be taken over until this is right:</strong></p><ul>{plan.errors!.map((e) => <li key={e}>{e}</li>)}</ul></div>}
          {plan.notes.map((note) => <p key={note} className="warned small wrap">{note}</p>)}
          {!bad && <><ChangeList changes={plan.changes} total={plan.total} hub={hub} />
            <div className="buttons"><button className="primary" disabled={!plan.total} onClick={() => run.mutate({ file: file!, remove, print: plan.print })}>{plan.total ? `Take over ${plural(plan.total, 'change')}` : 'Nothing to take over'}</button><button onClick={onClose}>Cancel</button></div></>}
        </>
      )}
    </Dialog>
  )
}
