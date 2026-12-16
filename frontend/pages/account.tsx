import { useState, type FormEvent } from 'react'
import { Bell, Mail, UserRound } from 'lucide-react'
import { api, href, go, Title, Empty, Load, useData, stamp, type Actions } from '../components/ui'

export function Account({
  route,
  token,
  next,
  actions,
}: {
  route: string
  token?: string
  next?: string
  actions: Actions
}) {
  const { user, smtp } = actions.session
  const [busy, set] = useState(false)
  const [error, fail] = useState('')
  const [success, done] = useState('')
  const titles: Record<string, string> = {
    login: 'Welcome back',
    register: 'Create your account',
    forgot: 'Forgot password',
    reset: 'Reset password',
    verify: 'Verify email',
    settings: 'Profile and settings',
  }
  const settings = route === 'settings'
  const register = route === 'register'
  const password = ['login', 'register', 'reset'].includes(route)
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const data = Object.fromEntries(new FormData(e.currentTarget))
    const body = settings
      ? { name: data.name, mail: !!data.mail }
      : token
        ? { ...data, token }
        : data
    fail('')
    done('')
    set(true)
    try {
      await api(settings ? '/profile' : '/auth/' + route, body, settings ? 'PUT' : 'POST')
      actions.refresh()
      if (route === 'forgot') done('If this account exists, a reset message has been queued.')
      else if (settings) actions.notice('Settings saved')
      else if (route === 'reset' || route === 'verify') {
        actions.notice(route === 'verify' ? 'Email verified' : 'Password changed. Sign in again.')
        location.replace(href(route === 'verify' && user ? 'settings' : 'login'))
      } else
        go(next && /^(product\/\d+|tracked|alerts|wishlist|inbox|settings)$/.test(next) ? next : '')
    } catch (e) {
      fail((e as Error).message)
    } finally {
      set(false)
    }
  }
  return (
    <div className="panel account pad">
      <span className="tile t0">{settings ? <UserRound /> : <Mail />}</span>
      <h1>{titles[route]}</h1>
      {settings && (
        <p>
          {user?.email} · {user?.role} · {user?.verified ? 'Verified' : 'Unverified'}
        </p>
      )}
      <form onSubmit={submit} className="form">
        {(register || settings) && (
          <label>
            Name
            <input
              name="name"
              autoComplete="name"
              required
              maxLength={60}
              defaultValue={user?.name}
            />
          </label>
        )}
        {['register', 'login', 'forgot'].includes(route) && (
          <label>
            Email address
            <input type="email" name="email" autoComplete="email" maxLength={254} required />
          </label>
        )}
        {password && (
          <label>
            Password
            <input
              name="password"
              type="password"
              autoComplete={route === 'login' ? 'current-password' : 'new-password'}
              minLength={route === 'login' ? 1 : 12}
              maxLength={128}
              placeholder={route === 'login' ? '' : 'At least 12 characters'}
              required
            />
          </label>
        )}
        {settings && (
          <>
            <label className="row">
              <input
                name="mail"
                type="checkbox"
                disabled={!user?.verified}
                defaultChecked={!!user?.mail}
              />{' '}
              {smtp ? 'Email me price alerts' : 'Preview price alerts locally'}
            </label>
            <small>
              {!user?.verified
                ? 'Verify your address to enable alerts.'
                : smtp
                  ? 'Save this preference and set a price rule on a tracked product.'
                  : 'Email delivery is off. The administrator can choose option 3 in Start-MarketHub.cmd to set up the sender for live mode.'}
            </small>
          </>
        )}
        {route === 'verify' && <p>Confirm that you own this email address.</p>}
        {error && (
          <div role="alert" className="error">
            {error}
          </div>
        )}
        {success && <p role="status">{success}</p>}
        <button className="primary" disabled={busy}>
          {busy
            ? 'Working…'
            : settings
              ? 'Save settings'
              : route === 'login'
                ? 'Sign in'
                : route === 'forgot'
                  ? 'Send reset link'
                  : titles[route]}
        </button>
        {route === 'login' && <a href={href('forgot')}>Forgot password?</a>}
        {['login', 'register', 'forgot'].includes(route) && (
          <a href={href(route === 'login' ? 'register' : 'login', next ? { next } : {})}>
            {route === 'login' ? 'Create a free account' : 'Back to sign in'}
          </a>
        )}
        {!smtp && route !== 'login' && (
          <small>
            Local mail preview is enabled. Messages are written to the private outbox folder.
          </small>
        )}
        {settings && (
          <>
            {!user?.verified && (
              <button
                type="button"
                onClick={() =>
                  api('/auth/resend', {})
                    .then(() =>
                      done(
                        smtp
                          ? 'Verification email queued. Check your inbox.'
                          : 'Verification queued for local preview.',
                      ),
                    )
                    .catch((e) => fail(e.message))
                }
              >
                Resend verification
              </button>
            )}
            <a href={href('forgot')}>Request a password reset</a>
            <button
              type="button"
              onClick={() =>
                api('/auth/logout', {})
                  .then(() => {
                    actions.refresh()
                    go('')
                  })
                  .catch((e) => fail(e.message))
              }
            >
              Sign out
            </button>
          </>
        )}
      </form>
    </div>
  )
}

type Note = {
  id: number
  message: string
  seen: number
  delivery: string
  created: number
  product: number
}
export function Inbox(actions: Actions) {
  const [page, set] = useState(1)
  const state = useData<Note[]>(
    '/notifications?page=' + page,
    actions.version + actions.session.unread,
  )
  async function read(id: number) {
    try {
      await api('/notifications/' + id + '/read', {})
      actions.refresh()
    } catch (e) {
      actions.notice((e as Error).message)
    }
  }
  return (
    <>
      <Title title="Notifications">
        <button onClick={() => read(0)} disabled={!actions.session.unread}>
          Mark all as read
        </button>
      </Title>
      <section className="panel pad">
        {!state.data ? (
          <Load {...state} />
        ) : !state.data.length ? (
          <Empty>No updates on this page.</Empty>
        ) : (
          state.data.map((n) => (
            <div key={n.id} className="offer">
              <div className="row">
                <Bell size={18} />
                <div>
                  <a
                    className={n.seen ? 'muted' : ''}
                    href={href('product/' + n.product)}
                    onClick={() => read(n.id)}
                  >
                    {n.message}
                  </a>
                  <small>
                    {stamp(n.created)} IST · {n.delivery}
                  </small>
                </div>
              </div>
              {!n.seen && <button onClick={() => read(n.id)}>Mark read</button>}
            </div>
          ))
        )}
      </section>
      <div className="row center">
        <button disabled={page <= 1} onClick={() => set(page - 1)}>
          Previous
        </button>
        <button disabled={state.data?.length !== 30} onClick={() => set(page + 1)}>
          Next
        </button>
      </div>
    </>
  )
}
