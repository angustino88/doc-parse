import { useSyncExternalStore } from 'react'

/**
 * What somebody has ticked off. It is only in this browser: the server does not know who asks.
 * A mark has the print of what was seen, so after a refresh it is gone from all that changed.
 */
const changed = new EventTarget()
const read = (key: string) => localStorage.getItem(`reviewed ${key}`) ?? '[]'

export function useReviewed(key: string) {
  const text = useSyncExternalStore((tell) => {
    changed.addEventListener('change', tell)
    addEventListener('storage', tell)
    return () => { changed.removeEventListener('change', tell); removeEventListener('storage', tell) }
  }, () => read(key))
  const done = new Set(JSON.parse(text) as string[])
  const toggle = (id: string) => {
    const next = new Set(JSON.parse(read(key)) as string[])
    if (!next.delete(id)) next.add(id)
    localStorage.setItem(`reviewed ${key}`, JSON.stringify([...next]))
    changed.dispatchEvent(new Event('change'))
  }
  return { done, toggle }
}
