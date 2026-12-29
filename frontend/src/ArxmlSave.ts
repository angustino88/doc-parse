import { useEffect, useState } from 'react'
import { call } from './api'
import type { Hub } from './Arxml'
import { type ArxmlFile, arxmlAddress, arxmlPath } from './arxml'
import { canKeep, pickFolder, recall, remember, writeFiles } from './local'

/** Brings the changed files to the PC: into the folder if the browser can do it, and else as a ZIP file. */
export function useWriter({ project, data, changed }: Hub) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const files = data.files.filter((f) => f.state !== 'same')
  const about = files.map((f) => `${f.path} ${f.state} ${f.sum}`).join()
  useEffect(() => { setError(null) }, [about]) // it was about files that are other ones now
  const state = files.some((f) => f.state === 'conflict') ? 'conflict' as const : files.length && files.every((f) => f.saved) ? 'saved' as const : 'open' as const

  const done = async () => {
    await call(`${arxmlPath(project.id)}/saved`, 'POST', { files: Object.fromEntries(files.map((f) => [f.path, f.sum])) })
    await changed()
  }
  const download = () => {
    const link = document.createElement('a')
    link.href = arxmlAddress(project.id, 'download')
    link.download = ''
    link.click()
  }
  const load = async (file: ArxmlFile) => {
    const answer = await fetch(arxmlAddress(project.id, 'file', { path: file.path }))
    if (!answer.ok) throw new Error(`“${file.path}” could not be loaded.`)
    return answer.blob()
  }
  const write = async (another = false) => {
    if (!canKeep()) { download(); return }
    setBusy(true)
    setError(null)
    try {
      const known = another ? undefined : await recall(project.id)
      const allowed = known && (await known.requestPermission?.({ mode: 'readwrite' })) === 'granted'
      const folder = allowed ? known : await pickFolder('readwrite')
      if (!folder) return
      await writeFiles(folder, files, load)
      if (folder !== known) await remember(project.id, folder)
      await done()
    } catch (problem) {
      const lost = ['NotFoundError', 'NotAllowedError', 'SecurityError'].includes((problem as Error).name)
      setError(lost ? new Error('The browser could not write into the folder. Choose the folder again, or download the files as ZIP, under “Changed here”.') : problem)
    } finally {
      setBusy(false)
    }
  }
  return { state, files, write, download, busy, error }
}
