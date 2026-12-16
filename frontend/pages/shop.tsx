import { useState, type FormEvent } from 'react'
import { Heart, BellPlus, ExternalLink, SlidersHorizontal, ArrowLeft, Check } from 'lucide-react'
import {
  confirmAction,
  api,
  href,
  go,
  Title,
  Empty,
  Pages,
  Load,
  useData,
  query,
  money,
  stamp,
  stocks,
  store,
  snapshot,
  range,
  Delta,
  type Actions,
  type Filters,
  type Product,
  type Results,
  type Watch,
} from '../components/ui'
import { Dates, History } from '../components/charts'
import { Thumb } from '../components/art'
import { cardTitle, cardSubtitle } from '../logic'

function CardName({ p }: { p: Product }) {
  const title = cardTitle(p.title)
  const subtitle = cardSubtitle(title, p.variant, p.region)
  return (
    <>
      <h2 title={p.title}>{title}</h2>
      {subtitle && <small>{subtitle}</small>}
    </>
  )
}

function HeartButton({ product, actions }: { product: Product; actions: Actions }) {
  const saved = !!product.watch?.saved
  const [busy, set] = useState(false)
  async function toggle() {
    if (!actions.session.user) return go('login', { next: 'product/' + product.id })
    set(true)
    try {
      await api('/watches/' + product.id, snapshot(product.watch, { saved: !saved }), 'PUT')
      actions.notice(saved ? 'Removed from wishlist' : 'Added to wishlist')
      actions.refresh()
    } catch (e) {
      actions.notice((e as Error).message)
    } finally {
      set(false)
    }
  }
  return (
    <button
      aria-pressed={saved}
      aria-label={saved ? 'Remove from wishlist' : 'Add to wishlist'}
      className="icon heart"
      onClick={toggle}
      disabled={busy}
    >
      <Heart size={19} fill={saved ? 'currentColor' : 'none'} />
    </button>
  )
}

const collections: Record<string, string> = {
  wishlist: 'saved',
  tracked: 'tracking',
  alerts: 'alerts',
}
const labels: Record<string, string> = {
  found: 'Results received',
  cached: 'Saved results',
  local: 'Recent prices',
  limit: 'Request limit reached',
  paused: 'Paused',
  unavailable: 'Temporarily unavailable',
  empty: 'No matching offers on this page',
}
export function Discover({
  route,
  params,
  actions,
}: {
  route: string
  params: Filters
  actions: Actions
}) {
  const collection = collections[route]
  const compare = route === 'compare'
  const discovery = !collection && actions.session.discovery
  const lookup = discovery && actions.lookup?.q === params.q ? actions.lookup : undefined
  const page = Number(params.page || 1)
  const extra = ['category', 'brand', 'minimum', 'maximum', 'stock', 'rating', 'label'].filter(
    (k) => params[k],
  ).length
  const [open, show] = useState(false)
  const defaultSort = compare ? 'gap' : collection ? 'recent' : ''
  const facets = useData<{ brand: string[]; category: string[] }>('/facets', actions.version)
  const state = useData<Results>(
    '/products?' + query({ ...params, collection, sort: params.sort || defaultSort }),
    actions.version,
  )
  const titles: Record<string, string> = {
    wishlist: 'Wishlist',
    tracked: 'Tracked products',
    alerts: 'Price alerts',
    compare: 'Compare prices',
    discover: params.q ? 'Search results' : 'Discover products',
  }
  function filter(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const values = Object.fromEntries(new FormData(e.currentTarget)) as Filters
    go(route, values)
  }
  return (
    <>
      <Title title={titles[route]}>
        {collection && (
          <a className="button primary" href={href('discover')}>
            Find products
          </a>
        )}
      </Title>
      <form className="catalog-tools" onSubmit={filter} key={query(params)}>
        <div className="row wrap">
          {collection ? (
            <input
              aria-label="Keywords"
              placeholder="Filter collection"
              name="q"
              maxLength={100}
              defaultValue={params.q}
            />
          ) : (
            <input type="hidden" name="q" value={params.q || ''} />
          )}
          <select
            aria-label="Marketplace"
            name="provider"
            defaultValue={params.provider}
            onChange={(e) => e.currentTarget.form?.requestSubmit()}
          >
            <option value="">Both marketplaces</option>
            <option value="amazon">Amazon.in</option>
            <option value="flipkart">Flipkart</option>
          </select>
          <select
            aria-label="Sort by"
            name="sort"
            defaultValue={params.sort || defaultSort}
            onChange={(e) => e.currentTarget.form?.requestSubmit()}
          >
            {!compare && !collection && <option value="">Best matches</option>}
            <option value="recent">Newest first</option>
            <option value="asc">Price · Low first</option>
            <option value="desc">Price · High first</option>
            <option value="discount">Largest discount</option>
            <option value="rating">Highest rating</option>
            <option value="gap">Largest gap</option>
          </select>
          <button
            type="button"
            aria-expanded={open}
            aria-controls="more-filters"
            onClick={() => show(!open)}
          >
            <SlidersHorizontal size={15} /> Filters{extra ? ' (' + extra + ')' : ''}
          </button>
          {collection && !open && <button className="primary">Apply</button>}
          {(!!extra || params.provider || params.sort || (collection && params.q)) && (
            <a href={href(route, collection ? {} : { q: params.q || '' })}>Clear filters</a>
          )}
          {state.data && (
            <span className="muted result-count">
              {state.data.total} {state.data.total === 1 ? 'product' : 'products'}
            </span>
          )}
        </div>
        <div id="more-filters" className="panel filters pad" hidden={!open}>
          {(['category', 'brand'] as const).map((name) => (
            <select
              aria-label={name}
              key={name + !!facets.data}
              name={name}
              data-loaded={!!facets.data}
              defaultValue={params[name] || ''}
            >
              <option value="">All {name === 'brand' ? 'brands' : 'categories'}</option>
              {(facets.data?.[name] || []).map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          ))}
          <input
            type="number"
            name="minimum"
            aria-label="Minimum price"
            placeholder="Min ₹"
            min="0"
            step=".01"
            defaultValue={params.minimum}
          />
          <input
            type="number"
            name="maximum"
            aria-label="Maximum price"
            placeholder="Max ₹"
            min="0"
            step=".01"
            defaultValue={params.maximum}
          />
          <select aria-label="Availability" name="stock" defaultValue={params.stock}>
            <option value="">All availability</option>
            {Object.entries(stocks).map(([v, k]) => (
              <option key={v} value={v}>
                {k}
              </option>
            ))}
          </select>
          <select aria-label="Minimum rating" name="rating" defaultValue={params.rating}>
            <option value="">All ratings</option>
            {[4.5, 4, 3, 2].map((v) => (
              <option key={v} value={v}>
                {v} stars &amp; up
              </option>
            ))}
          </select>
          {collection && (
            <input
              name="label"
              placeholder="Collection label"
              aria-label="Collection label"
              defaultValue={params.label}
            />
          )}
          <button className="primary">Apply</button>
        </div>
      </form>
      {discovery && (lookup || !actions.session.user) && (
        <section className="market-status" role="status">
          {!actions.session.user ? (
            <span>
              <a href={href('login')}>Sign in</a> to search both stores beyond the saved catalogue.
            </span>
          ) : lookup?.pending ? (
            <span>Checking store listings…</span>
          ) : lookup?.message ? (
            <span>{lookup.message}</span>
          ) : (
            lookup?.stores &&
            Object.entries(lookup.stores).map(([code, status]) => (
              <span key={code}>
                <b>{store(code)}</b> · {labels[status]}
              </span>
            ))
          )}
          {lookup?.stores?.amazon &&
            lookup.stores.flipkart &&
            actions.session.user &&
            ['found', 'empty', 'cached', 'local'].includes(lookup.stores.amazon) &&
            params.provider !== 'flipkart' &&
            (lookup.amazonPage === 2 ? (
              <span>Amazon.in · Page 2 checked</span>
            ) : (
              <button
                className="text"
                onClick={() => actions.searchProducts(route, { ...params, page: '1' }, 2)}
              >
                Check Amazon page 2 · up to 1 credit
              </button>
            ))}
        </section>
      )}
      {facets.error && <Load {...facets} />}
      {!state.data ? (
        <Load {...state} />
      ) : state.data.total === 0 ? (
        lookup?.pending ? null : (
          <Empty>
            {collection
              ? 'Open a product to save it or create an alert.'
              : discovery && !params.q
                ? 'Search for a product to find prices across stores.'
                : 'No matching products. Try fewer filters.'}
          </Empty>
        )
      ) : (
        <>
          <div className="grid">
            {state.data.items.map((p) => (
              <article key={p.id} className="panel product pad">
                <div className="save-action">
                  <HeartButton product={p} actions={actions} />
                </div>
                <a href={href('product/' + p.id)}>
                  <Thumb large art={p.art} offers={p.offers} />
                  <CardName p={p} />
                </a>
                <div className="offers">
                  {p.offers.map((o) => (
                    <div key={o.sku + o.provider} className="row between">
                      <span className={'merchant ' + o.provider}>{store(o.provider)}</span>
                      <b
                        className={
                          o.stock !== 'out' && o.price != null && o.price === p.best && p.gap
                            ? 'green'
                            : ''
                        }
                      >
                        {o.stock === 'out' ? 'Out of stock' : money(o.price)}
                      </b>
                    </div>
                  ))}
                </div>
                {collection && p.watch && (
                  <div className="muted">
                    {p.watch.label} {p.watch.tracking ? ' · Tracking' : ''}
                    {p.watch.target ? ' · Target ' + money(p.watch.target) : ''}
                    {p.watch.drop_pct ? ' · Drop ' + p.watch.drop_pct + '%' : ''}
                    {p.watch.low ? ' · New low' : ''}
                    {p.watch.restock ? ' · Restock' : ''}
                    {p.offers.map((o) =>
                      o.previous && o.price && o.stock !== 'out' ? (
                        <div key={o.provider}>
                          {store(o.provider)} <Delta value={100 * (o.price / o.previous - 1)} />
                        </div>
                      ) : null,
                    )}
                  </div>
                )}
                <div className="row between">
                  {p.gap != null ? (
                    <span className="green">
                      {p.gap ? money(p.gap) + ' difference' : 'Same price'}
                    </span>
                  ) : (
                    <small>{stamp(p.offers[0].at)} IST</small>
                  )}
                  <a href={href('product/' + p.id)}>{collection ? 'Manage' : 'View details'} →</a>
                </div>
              </article>
            ))}
          </div>
          <Pages
            page={page}
            size={12}
            total={state.data.total}
            select={(n) => go(route, { ...params, page: String(n) })}
          />
        </>
      )}
    </>
  )
}

function WatchForm({ p, actions }: { p: Product; actions: Actions }) {
  const w = p.watch
  const [busy, set] = useState(false)
  async function update(next: Partial<Watch>) {
    set(true)
    try {
      await api('/watches/' + p.id, snapshot(w, next), 'PUT')
      actions.refresh()
      actions.notice(next.tracking ? 'Tracking preferences saved' : 'Tracking stopped')
    } catch (e) {
      actions.notice((e as Error).message)
    } finally {
      set(false)
    }
  }
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const data = new FormData(e.currentTarget)
    void update({
      tracking: true,
      target: Number(data.get('target')) || null,
      drop_pct: Number(data.get('drop')) || null,
      low: data.has('low'),
      restock: data.has('restock'),
      label: String(data.get('label')),
    })
  }
  return (
    <form className="panel pad form" onSubmit={submit}>
      <h2 className="row">
        <BellPlus size={18} /> Price alerts
      </h2>
      <small>Leave the rules blank to track prices without alerts.</small>
      <label>
        Target price (₹)
        <input
          placeholder="Optional"
          name="target"
          min=".01"
          max="100000000"
          step=".01"
          type="number"
          defaultValue={w?.target ?? ''}
        />
      </label>
      <label>
        Minimum drop (%)
        <input
          placeholder="From previous listing price"
          name="drop"
          min=".01"
          max="100"
          type="number"
          step=".01"
          defaultValue={w?.drop_pct ?? ''}
        />
      </label>
      <label>
        Collection label
        <input name="label" maxLength={40} defaultValue={w?.label} placeholder="e.g. Home office" />
      </label>
      <label className="row">
        <input type="checkbox" name="low" defaultChecked={!!w?.low} /> New recorded low
      </label>
      <label className="row">
        <input type="checkbox" name="restock" defaultChecked={!!w?.restock} /> Back in stock
      </label>
      <button className="primary" disabled={busy}>
        <Check size={16} />
        {w?.tracking ? 'Update tracking' : 'Track product'}
      </button>
      {w?.tracking && (
        <button
          type="button"
          disabled={busy}
          onClick={async () => {
            if (
              await confirmAction(
                'Stop tracking?',
                p.title + ' will stop generating price and restock alerts.',
                'Stop tracking',
              )
            )
              void update({ tracking: false })
          }}
        >
          Stop tracking
        </button>
      )}
    </form>
  )
}

export function Detail({ id, actions }: { id: string; actions: Actions }) {
  const state = useData<Product>('/products/' + id, actions.version)
  const [filters, set] = useState<Filters>(range(30, Date.now()))
  const p = state.data
  if (!p) return <Load {...state} />
  return (
    <>
      <a className="row back" href={href('discover')}>
        <ArrowLeft size={16} /> Discover products
      </a>
      <Title title={p.title}>
        <HeartButton product={p} actions={actions} />
      </Title>
      <div className="columns">
        <section className="panel pad form">
          <div className="row wrap">
            <Thumb large art={p.art} offers={p.offers} />
            <div>
              <small>{[p.brand, p.model, p.category].filter(Boolean).join(' · ')}</small>
              {p.variant && <h2>{p.variant}</h2>}
              {p.region && <p>{p.region}</p>}
              <strong className="price">{money(p.best)}</strong>
              <small>Lowest observed listing · Recorded low {money(p.floor)}</small>
            </div>
          </div>
          <h2>Marketplace comparison</h2>
          {p.offers.map((o) => (
            <div className="offer" key={o.provider}>
              <div>
                <b>
                  {store(o.provider)} · {stocks[o.stock]}
                </b>
                <small>
                  {o.title} · {o.sku}
                </small>
                <small>
                  {stamp(o.at)} IST{o.rating != null ? ' · ' + o.rating + ' ★' : ''}{' '}
                  {o.reviews != null ? ' · ' + o.reviews + ' reviews' : ''}
                </small>
                {o.url ? (
                  <a href={o.url} target="_blank" rel="noopener noreferrer">
                    Open listing <ExternalLink size={13} />
                  </a>
                ) : (
                  <small>Listing link unavailable</small>
                )}
              </div>
              <div>
                <h2>{money(o.price)}</h2>
                {o.mrp && <small>List {money(o.mrp)}</small>}
                {o.discount != null && <span className="green">{o.discount}% off</span>}
              </div>
            </div>
          ))}
          {p.gap != null && <b>Price difference {money(p.gap)}</b>}
          <small>
            Listed prices only. Check delivery, local stock, coupons and payment offers at checkout.
          </small>
        </section>
        {actions.session.user ? (
          <WatchForm p={p} actions={actions} key={JSON.stringify(p.watch)} />
        ) : (
          <section className="panel pad form">
            <h2>Track this product</h2>
            <p>Set a target price and follow new lows or restocks.</p>
            <a className="button primary" href={href('login', { next: 'product/' + p.id })}>
              Sign in to track
            </a>
          </section>
        )}
      </div>
      <section className="panel pad">
        <div className="row wrap between">
          <h2>Price history</h2>
          <Dates filters={filters} set={set} />
        </div>
        {actions.session.discovery && (
          <p className="history-note">
            {p.watch?.tracking
              ? 'Tracking is on. New prices appear after successful scheduled checks while the server is running.'
              : 'For products found through store search, select Track product to schedule future checks. Previous prices cannot be retrieved from a new listing.'}
          </p>
        )}
        <History detail id={p.id} filters={filters} />
      </section>
    </>
  )
}
