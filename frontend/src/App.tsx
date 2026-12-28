import { useMemo } from 'react'
import { Account } from './Login'
import { ProjectPage } from './ProjectPage'
import { href, parse, useHash } from './route'
import { JoinSpace } from './Sharing'
import { readPlace } from './spaces'
import { Start } from './Start'
import { ThemeButton } from './ui'

export function App() {
  const hash = useHash()
  const route = useMemo(() => parse(hash), [hash])
  const place = useMemo(() => readPlace(hash), [hash])
  return (
    <div className="app">
      <header className="top">
        <a className="brand" href={href()}><img src="/icon.svg" alt="" width={22} height={22} />Doc Parse</a>
        <div id="top-slot" className="top-slot" />
        <ThemeButton />
        <Account />
      </header>
      {place?.join ? <JoinSpace key={place.join} id={place.space} link={place.join} />
        : place || !route.project || route.project === 'w' ? <Start at={place?.space} />
        : <ProjectPage key={route.project} route={route} />}
    </div>
  )
}
