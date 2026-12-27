import { useMemo } from 'react'
import { ProjectPage } from './ProjectPage'
import { href, parse, useHash } from './route'
import { Start } from './Start'
import { ThemeButton } from './ui'

export function App() {
  const hash = useHash()
  const route = useMemo(() => parse(hash), [hash])
  return (
    <div className="app">
      <header className="top">
        <a className="brand" href={href()}><img src="/icon.svg" alt="" width={22} height={22} />Doc Parse</a>
        <div id="top-slot" className="top-slot" />
        <ThemeButton />
      </header>
      {route.project ? <ProjectPage key={route.project} route={route} /> : <Start />}
    </div>
  )
}
