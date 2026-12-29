import { useSyncExternalStore } from 'react'

/** The address behind the #. So a table, with its filter and its row, can be sent as a link. */
export interface Route {
  project?: string
  variant?: string
  view: string
  query: URLSearchParams
}

export function parse(hash: string): Route {
  const [path = '', query = ''] = hash.replace(/^#\/?/, '').split('?')
  const [project, variant, view] = path.split('/').map((part) => decodeURIComponent(part))
  return { project: project || undefined, variant: variant || undefined, view: view || 'overview', query: new URLSearchParams(query) }
}

/** In the place of a variant. The ARXML files belong to the whole project, and no variant can have this ID. */
export const ARXML = '-'

type Values = Record<string, string | number | undefined>

export function href(project?: string, variant?: string, view?: string, query: Values = {}): string {
  const path = [project, variant, view].filter((part) => part !== undefined).map(encodeURIComponent).join('/')
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) if (value !== undefined && value !== '') search.set(key, String(value))
  const text = search.toString()
  return `#/${path}${text ? `?${text}` : ''}`
}

export const tableHref = (route: Route, id: string, row?: number) => href(route.project, route.variant, 'table', { id, row })

export function go(address: string, replace = false) {
  if (replace) {
    history.replaceState(null, '', address)
    dispatchEvent(new HashChangeEvent('hashchange'))
  } else location.hash = address
}

const subscribe = (changed: () => void) => {
  addEventListener('hashchange', changed)
  return () => removeEventListener('hashchange', changed)
}

export const useHash = () => useSyncExternalStore(subscribe, () => location.hash)
