import { useEffect, useState, type FormEvent } from 'react'
import { Mail } from 'lucide-react'
import { SearchFeed, type Feed } from '../components/SearchFeed'
import {
  confirmAction,
  Title,
  Load,
  api,
  useData,
  stamp,
  store,
  type Actions,
  type User,
} from '../components/ui'

type EmailTest = {
  id: number
  state: string
  attempts: number
  error: string | null
  updated: number
}
type Console = {
  last_test: EmailTest | null
  search1api: Feed
  users: User[]
  products: { id: number; title: string; variant: string; active: number; tracked: number }[]
  providers: { code: string; enabled: number; last_sync: number | null }[]
  jobs: {
    id: number
    kind: string
    provider: string
    state: string
    attempts: number
    error: string
    updated: number
  }[]
  audit: { id: number; at: number; actor: number | null; event: string; detail: string }[]
  metrics: Record<string, number>
  heartbeat: number
  observations: number
}
export default function Admin(actions: Actions) {
  const state = useData<Console>('/admin', actions.version)
  const d = state.data
  const [tab, set] = useState('Intake')
  const [busy, lock] = useState(false)
  const [batch, change] = useState(() => crypto.randomUUID())
  const [sending, setSending] = useState(false)
  const [queued, setQueued] = useState<EmailTest | null>(null)
  const latest = queued && (!d?.last_test || queued.id > d.last_test.id) ? queued : d?.last_test
  const pending = latest?.state === 'pending' || latest?.state === 'running'
  const { user, smtp } = actions.session
  const blocked = !user?.verified
    ? 'Verify your address in Settings to test email.'
    : !smtp
      ? 'Set up email with launcher option 3, then restart live mode.'
      : ''
  useEffect(() => {
    if (!pending || tab !== 'Jobs') return
    const timer = setInterval(() => {
      if (!document.hidden) state.retry()
    }, 3000)
    return () => clearInterval(timer)
  }, [tab, pending, state.retry])
  async function sendTest() {
    if (blocked || sending || pending || !user) return
    if (
      !(await confirmAction(
        'Send a simulated price drop?',
        `Send one test email to ${user.email} showing a drop from ₹18,990 to ₹14,999? This uses no search credits and leaves live prices unchanged.`,
        'Send test email',
      ))
    )
      return
    setSending(true)
    try {
      const job = await api<EmailTest>('/admin/test-email', { confirm: true })
      setQueued(job)
      set('Jobs')
      state.retry()
      actions.notice('Test email queued. Follow its status in Jobs.')
    } catch (e) {
      actions.notice((e as Error).message)
      state.retry()
    } finally {
      setSending(false)
    }
  }
  async function modify(path: string, data: unknown, post = false) {
    const scope = path.split('/')[0]
    const prompt: Record<string, string> = {
      users: 'Changing this account will end its active sessions.',
      providers: 'This changes new imports only. Existing prices will stay visible.',
      products: 'Hidden products stop generating alerts until restored.',
      jobs: 'The worker will retry this failed job.',
    }
    if (!(await confirmAction('Apply this change?', prompt[scope], 'Confirm'))) return
    try {
      await api('/admin/' + path, data, post ? 'POST' : 'PUT')
      actions.refresh()
      actions.notice('Changes saved')
    } catch (e) {
      actions.notice((e as Error).message)
    }
  }
  async function upload(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = e.currentTarget,
      data = new FormData(form),
      file = data.get('file') as File
    if (file.size > 500000) return actions.notice('Maximum file size is 500 KB')
    lock(true)
    try {
      const result = await api<{ rows: number; duplicate: boolean }>(
        '/admin/imports/' + data.get('provider'),
        { batch, content: await file.text() },
      )
      actions.notice(
        result.duplicate
          ? 'Already imported'
          : result.rows + (result.rows === 1 ? ' observation added' : ' observations added'),
      )
      change(crypto.randomUUID())
      form.reset()
      actions.refresh()
    } catch (e) {
      actions.notice((e as Error).message)
    } finally {
      lock(false)
    }
  }
  if (!d) return <Load {...state} />
  return (
    <>
      <Title title="Administration">
        <button onClick={actions.refresh}>Refresh</button>
        <button className="primary" disabled={!!blocked || pending || sending} onClick={sendTest}>
          <Mail size={16} />
          {sending ? 'Queuing…' : pending ? 'Test email in progress' : 'Test Email Notification'}
        </button>
      </Title>
      {blocked && <small>{blocked}</small>}
      <section className="panel pad">
        <div className="row between wrap">
          <b>
            {d.users.length} users · {d.products.length} products · {d.observations} observations
          </b>
          <span>Worker heartbeat {d.heartbeat ? stamp(d.heartbeat) : 'pending'}</span>
        </div>
        <p>
          HTTP responses since startup ·{' '}
          {Object.entries(d.metrics)
            .map(([status, n]) => status + ' × ' + n)
            .join(' · ')}
        </p>
        <div className="row wrap">
          {[
            'Intake',
            ...(actions.session.demo ? [] : ['Search1API']),
            'Users',
            'Products',
            'Jobs',
            'Audit',
          ].map((t) => (
            <button key={t} className={t === tab ? 'primary' : ''} onClick={() => set(t)}>
              {t}
            </button>
          ))}
        </div>
      </section>
      <section className="panel pad">
        <h2>{tab}</h2>
        {tab === 'Search1API' && <SearchFeed feed={d.search1api} actions={actions} />}
        {tab === 'Intake' && (
          <>
            {d.providers.map((p) => (
              <div className="offer" key={p.code}>
                <div>
                  <strong>{store(p.code)}</strong>
                  <small>
                    Snapshots · {p.last_sync ? stamp(p.last_sync) : 'No snapshots'} ·{' '}
                    {p.enabled ? 'Enabled' : 'Paused'}
                  </small>
                </div>
                <button onClick={() => modify('providers/' + p.code, { enabled: !p.enabled })}>
                  {p.enabled ? 'Pause intake' : 'Resume intake'}
                </button>
              </div>
            ))}
            <form className="form" onSubmit={upload}>
              <h2>Import a snapshot</h2>
              <p>
                {actions.session.demo
                  ? 'Demo database only. Use test fixtures here.'
                  : 'Import only records approved for tracking, display and export.'}
              </p>
              <label>
                Marketplace
                <select name="provider" required onChange={() => change(crypto.randomUUID())}>
                  {d.providers
                    .filter((p) => p.enabled)
                    .map((p) => (
                      <option key={p.code} value={p.code}>
                        {store(p.code)}
                      </option>
                    ))}
                </select>
              </label>
              <label>
                CSV or JSON · 500 KB maximum
                <input
                  type="file"
                  required
                  name="file"
                  accept=".csv,.json"
                  onChange={() => change(crypto.randomUUID())}
                />
              </label>
              <small>
                Required columns are sku and title. Supply shared_id, brand, model and variant for
                cross-store matching. Prices are INR.
              </small>
              <label className="row">
                <input type="checkbox" required /> I have permission to use these records.
              </label>
              <button className="primary" disabled={busy || !d.providers.some((p) => p.enabled)}>
                Import snapshot
              </button>
            </form>
          </>
        )}
        {tab === 'Users' &&
          d.users.map((u) => (
            <div key={u.id} className="offer">
              <div>
                {u.name}
                <small>
                  {u.email} · {u.active ? 'Active' : 'Disabled'}
                </small>
              </div>
              <div className="row wrap">
                <select
                  aria-label={'Role for ' + u.email}
                  disabled={u.id === actions.session.user?.id}
                  value={u.role}
                  onChange={(e) =>
                    modify('users/' + u.id, { role: e.target.value, active: !!u.active })
                  }
                >
                  {['buyer', 'analyst', 'seller', 'admin'].map((r) => (
                    <option key={r}>{r}</option>
                  ))}
                </select>
                <button
                  disabled={u.id === actions.session.user?.id}
                  onClick={() => modify('users/' + u.id, { role: u.role, active: !u.active })}
                >
                  {u.active ? 'Disable' : 'Enable'}
                </button>
              </div>
            </div>
          ))}
        {tab === 'Products' &&
          d.products.map((p) => (
            <div className="offer" key={p.id}>
              <div>
                {p.title}
                <small>
                  {p.variant} · {p.tracked} trackers
                </small>
              </div>
              <button onClick={() => modify('products/' + p.id, { enabled: !p.active })}>
                {p.active ? 'Hide' : 'Restore'}
              </button>
            </div>
          ))}
        {tab === 'Jobs' && latest && (
          <div className="offer" role="status">
            <div>
              <strong>
                Your test email #{latest.id} · {latest.state}
              </strong>
              <small>
                {latest.state === 'sent'
                  ? 'The mail server accepted the sample. Check your inbox and spam folder.'
                  : latest.state === 'failed'
                    ? `Delivery failed (${latest.error}). Check sender settings before sending another test.`
                    : latest.state === 'cancelled'
                      ? 'The sender or account is no longer eligible.'
                      : 'Waiting for the worker. The status updates automatically.'}
              </small>
              {!pending && <small>Wait one minute between tests.</small>}
            </div>
          </div>
        )}
        {tab === 'Jobs' &&
          (!d.jobs.length
            ? !latest && 'No jobs yet'
            : d.jobs.map((j) => (
                <div className="offer" key={j.id}>
                  <div>
                    #{j.id} {j.kind} {j.provider} · {j.state} · {j.attempts} attempts
                    <small>
                      {stamp(j.updated)} {j.error}
                    </small>
                  </div>
                  {j.state === 'failed' && j.kind !== 'test_email' && (
                    <button onClick={() => modify('jobs/' + j.id + '/retry', {}, true)}>
                      Retry
                    </button>
                  )}
                </div>
              )))}
        {tab === 'Audit' &&
          d.audit.map((a) => (
            <div key={a.id} className="offer">
              <div>
                {a.event} · {a.detail}
                <small>
                  {stamp(a.at)} · {a.actor || 'system'}
                </small>
              </div>
            </div>
          ))}
      </section>
    </>
  )
}
