import { Component, lazy, Suspense, useEffect, useRef, useState, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import {
  LayoutDashboard,
  Compass,
  GitCompareArrows,
  Heart,
  Bell,
  LineChart,
  Search,
  Settings,
  ShieldCheck,
  ChartNoAxesCombined,
  Menu,
  BellRing,
  ChartColumn,
  ArrowRight,
  UserRound,
} from 'lucide-react'
import {
  api,
  Close,
  Empty,
  go,
  href,
  Load,
  useData,
  type Actions,
  type Filters,
  type Lookup,
  type Session,
} from './components/ui'
import { Overview } from './components/charts'
import { Detail, Discover } from './pages/shop'
import { Account, Inbox } from './pages/account'
import './style.css'

const Reports = lazy(() => import('./pages/reports'))
const Admin = lazy(() => import('./pages/admin'))
class Guard extends Component<{ children: ReactNode }, { broken: boolean }> {
  state = { broken: false }
  static getDerivedStateFromError() {
    return { broken: true }
  }
  render() {
    return this.state.broken ? (
      <Empty>
        Unable to display this page.<button onClick={() => location.reload()}>Reload</button>
      </Empty>
    ) : (
      this.props.children
    )
  }
}
function App() {
  const [hash, navigate] = useState(location.hash)
  const [menu, open] = useState(false)
  const [message, notice] = useState('')
  const [version, change] = useState(0)
  const search = useRef<HTMLInputElement>(null)
  const [lookup, setLookup] = useState<Lookup>()
  const requestId = useRef(0)
  const state = useData<Session>('/session', version)
  const [path, raw] = hash.slice(2).split('?')
  const [route = '', id] = (path || '').split('/')
  const params = Object.fromEntries(new URLSearchParams(raw))
  useEffect(() => {
    function nav() {
      navigate(location.hash)
      open(false)
      window.scrollTo(0, 0)
    }
    function key(e: KeyboardEvent) {
      if (e.key === 'Escape') open(false)
      if (e.key === '/' && !/INPUT|TEXTAREA|SELECT/.test((e.target as HTMLElement)?.tagName)) {
        e.preventDefault()
        search.current?.focus()
      }
    }
    window.addEventListener('hashchange', nav)
    window.addEventListener('keydown', key)
    return () => {
      window.removeEventListener('hashchange', nav)
      window.removeEventListener('keydown', key)
    }
  }, [])
  useEffect(() => {
    const timer = setTimeout(() => notice(''), 4500)
    return () => clearTimeout(timer)
  }, [message])
  useEffect(() => {
    const timer = setInterval(() => {
      if (!document.hidden) state.retry()
    }, 30000)
    return () => clearInterval(timer)
  }, [state.retry])
  if (!state.data) return <Load {...state} />
  const session = state.data,
    user = session.user
  async function searchProducts(destination: string, filters: Filters, amazonPage = 1) {
    const raw = (filters.q || '').trim()
    const task = ++requestId.current
    let q = raw
    if (raw.includes('://')) {
      try {
        const link = new URL(raw)
        q = (
          link.searchParams.get('pid') ||
          link.pathname.match(/\/(?:dp|gp\/product|gp\/aw\/d)\/([A-Za-z0-9]{10})/)?.[1] ||
          ''
        ).slice(0, 80)
      } catch {
        q = ''
      }
      if (!q) {
        notice('Use a full Amazon.in or Flipkart product link.')
        return
      }
    }
    go(destination, { ...filters, q })
    setLookup(undefined)
    if (!q || !session.discovery || !session.user || !['discover', 'compare'].includes(destination))
      return
    setLookup({ q, pending: true, amazonPage })
    try {
      const result = await api<Lookup>(
        '/discovery',
        amazonPage === 2 ? { q: raw, amazon_page: 2 } : { q: raw },
      )
      if (task === requestId.current) {
        setLookup({
          ...result,
          q,
          amazonPage,
          stores: amazonPage === 2 ? { ...lookup?.stores, ...result.stores } : result.stores,
        })
        change((x) => x + 1)
      }
    } catch (e) {
      if (task === requestId.current) setLookup({ q, message: (e as Error).message })
    }
  }
  const actions: Actions = {
    session,
    version,
    notice,
    refresh: () => change((x) => x + 1),
    searchProducts,
    lookup,
  }
  const elevated = user && user.role !== 'buyer'
  const nav = (url: string, name: string, Icon: typeof Heart) => (
    <a
      key={url}
      aria-current={route === url ? 'page' : undefined}
      href={href(url)}
      onClick={() => open(false)}
    >
      <Icon size={19} />
      {name}
      {url === 'inbox' && session.unread > 0 && <em>{session.unread}</em>}
    </a>
  )
  function page() {
    if (['login', 'register', 'forgot', 'reset', 'verify'].includes(route))
      return <Account route={route} token={id} next={params.next} actions={actions} />
    if (!route) return <Overview {...actions} />
    if (route === 'product' && id && /^\d+$/.test(id)) return <Detail id={id} actions={actions} />
    if (['discover', 'compare'].includes(route))
      return <Discover route={route} params={params} actions={actions} />
    if (
      ['tracked', 'wishlist', 'alerts', 'inbox', 'settings', 'reports', 'admin'].includes(route) &&
      !user
    )
      return <Account route="login" next={route} actions={actions} />
    if (['tracked', 'wishlist', 'alerts'].includes(route))
      return <Discover route={route} params={params} actions={actions} />
    if (route === 'inbox') return <Inbox {...actions} />
    if (route === 'settings') return <Account route={route} actions={actions} />
    if (route === 'reports' && elevated) return <Reports {...actions} />
    if (route === 'admin' && user?.role === 'admin') return <Admin {...actions} />
    return (
      <Empty>
        {['reports', 'admin'].includes(route) ? 'Access restricted' : 'Page not found'}
        <a href="#/">Back to overview</a>
      </Empty>
    )
  }
  return (
    <div className="shell">
      <a
        className="skip"
        href="#/"
        onClick={(e) => {
          e.preventDefault()
          document.querySelector('main')?.focus()
        }}
      >
        Skip navigation
      </a>
      {menu && <button className="shade" aria-label="Close menu" onClick={() => open(false)} />}
      <aside className={menu ? 'open' : ''}>
        <div className="brand row">
          <a href="#/" className="row">
            <span>
              <ChartNoAxesCombined size={23} strokeWidth={2.6} />
            </span>
            MarketHub
          </a>
          <div className="mobile">
            <Close onClick={() => open(false)} />
          </div>
        </div>
        <nav aria-label="Main">
          <small>Workspace</small>
          {nav('', user ? 'Dashboard' : 'Overview', LayoutDashboard)}
          {nav('discover', 'Discover', Compass)}
          {nav('compare', 'Compare prices', GitCompareArrows)}
          {elevated &&
            nav('reports', user?.role === 'seller' ? 'Seller analytics' : 'Analytics', ChartColumn)}
          {user?.role === 'admin' && nav('admin', 'Administration', ShieldCheck)}
          <small>My collection</small>
          {nav('wishlist', 'Wishlist', Heart)}
          {nav('tracked', 'Tracked products', LineChart)}
          {nav('alerts', 'Price alerts', BellRing)}
          {nav('inbox', 'Notifications', Bell)}
        </nav>
        <div className="bottom">
          <nav>{nav('settings', 'Settings', Settings)}</nav>
        </div>
      </aside>
      <div className="workspace">
        <header>
          <button
            className="icon mobile"
            aria-label="Open menu"
            aria-expanded={menu}
            onClick={() => open(true)}
          >
            <Menu />
          </button>
          <form
            className="row search"
            onSubmit={(e) => {
              e.preventDefault()
              void searchProducts('discover', { q: search.current!.value })
            }}
          >
            <Search size={19} />
            <input
              key={params.q}
              defaultValue={params.q}
              ref={search}
              type="search"
              maxLength={session.discovery ? 2048 : 100}
              placeholder={
                session.discovery
                  ? 'Search products or paste a store link'
                  : 'Search products, brands...'
              }
              aria-label="Search products"
            />
            <kbd>/</kbd>
          </form>
          <div className="spacer" />
          <span className="mode">
            <i />
            {session.demo ? 'Demo mode' : session.discovery ? 'Store search' : 'Imports'}
          </span>
          {user ? (
            <>
              <a className="icon inbox" aria-label="View notifications" href="#/inbox">
                <Bell size={20} />
                {session.unread > 0 && <i />}
              </a>
              <a className="row identity" href="#/settings">
                <span className="avatar">{user.name.slice(0, 1).toUpperCase()}</span>
                <div>
                  <b>{user.name}</b>
                  <small>{user.role}</small>
                </div>
              </a>
            </>
          ) : (
            <>
              <a className="signin" href="#/login">
                Sign in
              </a>
              <a className="button primary signup" href="#/register">
                <UserRound size={16} /> <span>Sign up</span>
                <ArrowRight size={15} />
              </a>
            </>
          )}
        </header>
        <main tabIndex={-1}>
          <Guard key={hash + ':' + (user?.id || 0) + user?.role}>
            <Suspense fallback={<div className="skeleton" />}>{page()}</Suspense>
          </Guard>
          {session.demo && <footer>Demo prices are simulated.</footer>}
        </main>
      </div>
      {message && (
        <div className="toast" role="status">
          {message}
          <Close onClick={() => notice('')} />
        </div>
      )}
    </div>
  )
}
createRoot(document.getElementById('root')!).render(<App />)
