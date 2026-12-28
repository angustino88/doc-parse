import { useQuery, useQueryClient } from '@tanstack/react-query'
import { type ReactNode, useEffect, useState } from 'react'
import { ApiError, call, type LoginConfig, type User } from './api'
import { finishLogin, startLogin } from './entra'
import { Loading } from './Muncher'
import { ErrorText, Popup, ThemeButton } from './ui'

const ME = { queryKey: ['me'], queryFn: () => call<User>('/auth/me'), staleTime: Infinity, retry: false }
export const useMe = () => useQuery(ME)
/** Without a login there is nobody to share with. */
export const useAlone = () => !!useMe().data?.local

/** Shows the tool only to people who have signed in. */
export function LoginGate({ children }: { children: ReactNode }) {
  const client = useQueryClient()
  const config = useQuery({ queryKey: ['login-config'], queryFn: () => call<LoginConfig>('/auth/config'), staleTime: Infinity })
  const login = useQuery({
    queryKey: ['finish-login'], queryFn: () => finishLogin(config.data!), enabled: config.isSuccess,
    staleTime: Infinity, gcTime: Infinity, retry: false,
  })
  const me = useQuery({ ...ME, enabled: login.isFetched })
  useEffect(() => {
    const ended = () => void client.invalidateQueries({ queryKey: ['me'] })
    addEventListener('session-ended', ended)
    return () => removeEventListener('session-ended', ended)
  }, [client])

  const signedOut = me.error instanceof ApiError && me.error.status === 401
  if (config.data && signedOut) return <LoginPage config={config.data} failed={login.error} />
  const error = config.error ?? me.error
  if (error) return <main className="center"><ErrorText error={error} /></main>
  return me.data ? children : <Loading text="Starting" />
}

function LoginPage({ config, failed }: { config: LoginConfig; failed: unknown }) {
  const [error, setError] = useState(failed)
  return (
    <div className="app">
      <header className="top"><span className="brand"><img src="/icon.svg" alt="" width={22} height={22} />Doc Parse</span><span className="spacer" /><ThemeButton /></header>
      <main className="center login">
        <h1>Review generated BSW configuration</h1>
        <p className="muted">See what changed between two versions of an AUTOSAR basic software, look up any event, DTC or signal, and share it with your team.</p>
        <ErrorText error={error} />
        <button className="primary" onClick={() => startLogin(config).catch(setError)}>Sign in with Microsoft</button>
      </main>
    </div>
  )
}

export function Account() {
  const [open, setOpen] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const user = useMe().data
  if (!user || user.local) return null
  const signOut = async () => {
    try {
      await call('/auth/logout', 'POST')
      // Nothing of this person may stay in the memory for the next one
      history.replaceState(null, '', location.pathname)
      location.reload()
    } catch (problem) { setError(problem) }
  }
  return (
    <Popup open={open} onClose={() => setOpen(false)} button={
      <button className="quiet" aria-expanded={open} aria-label={`Account of ${user.name}`} onClick={() => setOpen(!open)}><span className="name account-name">{user.name}</span><span aria-hidden>▾</span></button>
    }>
      <section className="account" aria-label="Your account">
        <div><strong>{user.name}</strong>{user.admin && <> <span className="tag">Administrator</span></>}<br /><span className="muted small wrap">{user.username}</span></div>
        <ErrorText error={error} />
        <button onClick={() => void signOut()}>Sign out</button>
      </section>
    </Popup>
  )
}
