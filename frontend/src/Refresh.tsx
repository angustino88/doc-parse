import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { call, type Project, send } from './api'
import { batches, choose, fromInput, isArchive, type Picked } from './files'
import { canKeep, filesOf, pickFolder, recall, remember } from './local'
import { Loading } from './Muncher'
import { href } from './route'
import { align, changes, type Stored } from './sync'
import { Dialog, message, plural } from './ui'

/**
 * Brings the files of this PC into the project that is already there. Only what is different is sent, and only the
 * variants that have it are read again. It also looks by itself when the page is opened, if the browser still allows it.
 */
export function Refresh({ project, variant }: { project: Project; variant?: string }) {
  const client = useQueryClient()
  const folder = useRef<FileSystemDirectoryHandle>(undefined)
  const busy = useRef(false)
  const input = useRef<HTMLInputElement>(null)
  const [step, setStep] = useState('')
  const [said, setSaid] = useState<{ text: string; bad?: boolean; changes?: string } | null>(null)
  const [other, setOther] = useState<{ files: Picked[]; name: string } | null>(null)
  const { id } = project
  const now = useRef({ project, variant })
  now.current = { project, variant }
  const base = `/projects/${encodeURIComponent(id)}`

  const run = useCallback(async (read: () => Promise<Picked[]>, { quiet = false, sure = false } = {}) => {
    if (busy.current) return
    busy.current = true
    setSaid(null)
    try {
      setStep('Looking for changes')
      const [picked, stored] = await Promise.all([read(), call<Stored[]>(`${base}/source`)])
      const useful = choose(picked).filter(({ path }) => !isArchive(path))
      if (!useful.length) throw new Error('This folder has no C, header, CSV, TXT or ARXML files.')
      const { files, known } = align(useful, stored)
      if (!known && !sure) {
        // Never by itself: it would replace everything
        if (!quiet) setOther({ files: picked, name: useful[0]!.path.split('/')[0]! })
        return
      }
      const found = await changes(files, stored)
      if (!found.send.length && !found.gone) {
        if (!quiet) setSaid({ text: 'Nothing changed' })
        return
      }
      setStep(found.send.length ? `Sending ${plural(found.send.length, 'file')}` : 'Removing files')
      const ready = now.current.project.variants.filter((v) => v.status === 'ready').map((v) => v.id)
      const update = `${base}/update/${(await call<{ id: string }>(`${base}/update`, 'POST')).id}`
      for (const batch of batches(found.send)) {
        const form = new FormData()
        for (const { path, file } of batch) form.append('files', file, path)
        await send(`${update}/files`, form, () => {}, new AbortController().signal)
      }
      const done = await call<{ project: Project; changed: number; read: string[]; before: string | null }>(`${update}/apply`, 'POST', { paths: files.map((f) => f.path) })
      client.setQueryData(['project', id], done.project)
      // The variant that somebody looks at, if it changed, and else the first one that did
      const both = done.read.filter((v) => ready.includes(v))
      const shown = both.find((v) => v === now.current.variant) ?? both[0]
      setSaid({
        text: done.changed ? `${plural(done.changed, 'file')} refreshed` : 'Nothing changed',
        changes: done.before && shown ? href(id, shown, 'compare', { in: done.before, with: shown }) : undefined,
      })
    } catch (problem) {
      const lost = (problem as Error).name === 'NotFoundError' || (problem as Error).name === 'NotReadableError'
      if (lost) folder.current = undefined // the next click asks for it
      if (!quiet) setSaid({ text: lost ? 'The folder was moved, or changed just now. Refresh again to choose it.' : message(problem), bad: true })
    } finally {
      busy.current = false
      setStep('')
    }
  }, [base, client, id])

  const first = useRef(project.status)
  useEffect(() => {
    void (async () => {
      folder.current ??= await recall(id)
      const allowed = folder.current && (await folder.current.queryPermission?.({ mode: 'read' })) === 'granted'
      if (allowed && first.current !== 'working') await run(() => filesOf(folder.current!), { quiet: true })
    })()
  }, [id, run])

  const pick = async () => {
    setOther(null)
    if (!canKeep()) { input.current?.click(); return }
    try {
      const chosen = await pickFolder()
      if (!chosen) return
      folder.current = chosen
      await run(() => filesOf(chosen))
      if (folder.current === chosen) await remember(id, chosen)
    } catch { input.current?.click() } // the browser has the picker but does not allow it here
  }
  const refresh = async () => {
    const known = folder.current
    if (known && (await known.requestPermission?.({ mode: 'read' })) === 'granted') await run(() => filesOf(known))
    else if (known) setSaid({ text: 'The browser did not allow it to read the folder.', bad: true })
    else await pick()
  }

  return (
    <>
      <button className="quiet" disabled={!!step || project.status === 'working'} onClick={() => void refresh()}
        title="Loads what changed in the folder on this PC. The first time, or if the browser cannot remember it, it asks for the folder.">↻ Refresh</button>
      {step && <Loading small now text={step} />}
      <span className={`refresh-says small${said?.bad ? ' bad' : ''}`} role="status">{!step && said?.text}{!step && said?.changes && <> <a href={said.changes} onClick={() => setSaid(null)}>What changed</a></>}</span>
      <input ref={input} type="file" hidden aria-label="Folder to refresh from" {...{ webkitdirectory: '' }}
        onChange={(e) => { const files = fromInput(e.target.files ?? []); e.target.value = ''; if (files.length) void run(async () => files) }} />
      {other && createPortal( // the top bar has its own colors
        <Dialog title="Is this the right folder?" onClose={() => setOther(null)}>
          <p>“{other.name}” has none of the files of “{project.name}” in the same place. If you go on, all files of the project are replaced.</p>
          <div className="buttons">
            <button className="primary" onClick={() => void pick()}>Choose another folder</button>
            <button className="danger" onClick={() => { setOther(null); void run(async () => other.files, { sure: true }) }}>Replace all files</button>
          </div>
        </Dialog>, document.body,
      )}
    </>
  )
}
