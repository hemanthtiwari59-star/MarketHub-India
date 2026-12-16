import { useState, type FormEvent } from 'react'
import { api, confirmAction, stamp, store, type Actions } from './ui'

type Target = {
  id: number
  provider: string
  sku: string
  enabled: number
  attempted: number | null
  automatic: number
  received: number | null
  error: string | null
  due: number
}
export type Feed = {
  active: boolean
  discovery: boolean
  attempts: number
  limit: number
  seconds: number
  blocked: string | null
  cooldown: number
  targets: Target[]
}

export function SearchFeed({ feed, actions }: { feed: Feed; actions: Actions }) {
  const [busy, setBusy] = useState(false)
  const [paired, setPaired] = useState(false)
  const [message, setMessage] = useState('')
  const remaining = Math.max(0, feed.limit - feed.attempts)
  const next = feed.cooldown > Date.now() ? stamp(feed.cooldown) : null
  async function discovery() {
    const enabled = !feed.discovery
    if (
      !(await confirmAction(
        enabled ? 'Enable buyer search?' : 'Pause buyer search?',
        enabled
          ? 'Confirm you have permission to fetch, store, compare, display and export prices and send alerts. Signed-in users can spend shared API credits by searching and tracking products.'
          : 'Buyers can still view saved prices. Automatic checks for buyer discoveries will pause. Manually scheduled checks continue.',
        enabled ? 'Enable search' : 'Pause search',
      ))
    )
      return
    setBusy(true)
    try {
      await api('/admin/discovery', { enabled }, 'PUT')
      actions.refresh()
      actions.notice(enabled ? 'Buyer search enabled' : 'Buyer search paused')
    } catch (e) {
      actions.notice((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = e.currentTarget
    const data = Object.fromEntries(new FormData(form))
    setBusy(true)
    setMessage('')
    try {
      await api('/admin/search1api', { ...data, authorized: true })
      form.reset()
      setPaired(false)
      actions.notice('Listings scheduled. Refresh to check results.')
      actions.refresh()
    } catch (e) {
      setMessage((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  async function toggle(t: Target) {
    setBusy(true)
    try {
      await api('/admin/search1api/' + t.id, { enabled: !t.enabled }, 'PUT')
      actions.refresh()
    } catch (e) {
      actions.notice((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      {!feed.active ? (
        <p>
          Scheduled product lookups are off. Start the server with{' '}
          <code>python -m backend --search1api</code> to use a private API key.
        </p>
      ) : (
        <>
          <div className="row between wrap">
            <strong>
              {remaining} of {feed.limit} local requests left
            </strong>
            <span>
              {feed.seconds === 86400 ? 'Once a day' : 'Every ' + feed.seconds + ' seconds'} per
              listing
            </span>
          </div>
          <p>
            Each successful lookup costs one credit. The local cap counts all attempts and persists
            across restarts. Check the provider dashboard for your actual balance.
          </p>
          {feed.blocked ? (
            <p role="alert">{feed.blocked} · Check your key and credits, then restart MarketHub.</p>
          ) : !remaining ? (
            <p role="alert">Request limit reached. Scheduled lookups have stopped.</p>
          ) : next ? (
            <p role="status">Lookups paused until {next} IST.</p>
          ) : null}
        </>
      )}
      {(feed.active || feed.discovery) && (
        <div className="offer">
          <div>
            <strong>Buyer search · {feed.discovery && feed.active ? 'Enabled' : 'Off'}</strong>
            <small>
              Search both stores on demand. Only tracked discoveries get scheduled price checks.
            </small>
            <small>
              New searches use up to two requests. Checking Amazon page 2 uses up to one more.
              Recent results are shared for six hours.
            </small>
          </div>
          <button className={feed.discovery ? '' : 'primary'} disabled={busy} onClick={discovery}>
            {feed.discovery ? 'Pause buyer search' : 'Enable buyer search'}
          </button>
        </div>
      )}
      {feed.targets.map((t) => (
        <div className="offer" key={t.id}>
          <div>
            <strong>
              {store(t.provider)} · {t.sku}
              {t.automatic ? ' · Buyer tracking' : ''}
            </strong>
            <small>
              {t.received
                ? 'Last price check ' + stamp(t.received) + ' IST'
                : 'No observations yet'}
              {t.enabled ? (t.due ? ' · Due ' + stamp(t.due) + ' IST' : ' · Queued') : ' · Paused'}
            </small>
            {t.error && (
              <small role="status">
                {t.error} · {t.attempted && stamp(t.attempted)} IST
              </small>
            )}
          </div>
          <button disabled={busy} onClick={() => toggle(t)}>
            {t.enabled ? 'Pause listing' : 'Resume listing'}
          </button>
        </div>
      ))}
      {feed.active && (
        <form className="form" onSubmit={save}>
          <h2>Schedule price checks</h2>
          <small>
            Optional for administrators. These listings refresh even without a buyer tracking them.
          </small>
          <p>
            Enter one listing or a verified pair. Use full store links. Pausing intake in the Intake
            tab also pauses checks for that store.
          </p>
          <label>
            Amazon India ASIN or product URL
            <input
              name="amazon"
              maxLength={2048}
              placeholder="10-character ASIN or https://www.amazon.in/…"
            />
          </label>
          <label>
            Flipkart product URL
            <input
              name="flipkart"
              type="url"
              maxLength={2048}
              placeholder="https://www.flipkart.com/…/p/…?pid=…"
            />
          </label>
          <label>
            Category
            <input name="category" maxLength={180} placeholder="Optional" />
          </label>
          <label className="row">
            <input type="checkbox" checked={paired} onChange={(e) => setPaired(e.target.checked)} />{' '}
            Match the same variant across stores
          </label>
          {paired && (
            <>
              <small>
                Verify both listings share the same model, colour, capacity and region. These
                identifiers stay fixed after import.
              </small>
              <label>
                Verified shared ID
                <input
                  name="shared_id"
                  maxLength={180}
                  required
                  placeholder="GTIN or your verified reference"
                />
              </label>
              <label>
                Brand
                <input name="brand" maxLength={180} required />
              </label>
              <label>
                Model
                <input name="model" maxLength={180} required />
              </label>
              <label>
                Exact variant
                <input name="variant" maxLength={180} required />
              </label>
              <label>
                Region
                <input
                  name="region"
                  maxLength={180}
                  placeholder="Leave blank for national listings"
                />
              </label>
            </>
          )}
          <label className="row">
            <input type="checkbox" required /> I have permission to retrieve, store, display,
            compare and export these prices and send alerts.
          </label>
          {message && <div role="alert">{message}</div>}
          <button className="primary" disabled={busy || !remaining || !!feed.blocked}>
            Schedule checks
          </button>
        </form>
      )}
    </>
  )
}
