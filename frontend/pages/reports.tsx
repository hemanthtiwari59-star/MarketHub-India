import { useState } from 'react'
import { Download } from 'lucide-react'
import { Dates, Drops, Rows, Summary } from '../components/charts'
import {
  api,
  Empty,
  Title,
  Load,
  prefix,
  query,
  range,
  useData,
  money,
  type Actions,
  type Filters,
  type Report,
} from '../components/ui'

function Bars({ values, price = false }: { values: Record<string, number>; price?: boolean }) {
  return (
    <>
      {Object.entries(values).map(([key, n]) => (
        <div className="bar" key={key}>
          <div className="row between">
            <span>{key}</span>
            <b>{price ? money(n) : n}</b>
          </div>
          <progress value={n} max={Math.max(...Object.values(values), 1)} />
        </div>
      ))}
    </>
  )
}
export default function Reports({ session, version, notice }: Actions) {
  const seller = session.user?.role === 'seller'
  const [filters, set] = useState<Filters>(range(30, Date.now()))
  const [category, choose] = useState('')
  const [provider, select] = useState('')
  const [tracked, track] = useState(false)
  const facets = useData<{ category: string[] }>('/facets')
  const path = '/reports?' + query({ ...filters, category, provider, tracked })
  const state = useData<Report & { followed: string[] }>(path, version)
  const report = state.data
  const following = report?.followed.includes(category)
  async function toggleCategory() {
    try {
      await api('/reports/categories', { category, follow: !following }, 'PUT')
      notice(following ? 'Removed category' : 'Category saved')
      state.retry()
    } catch (e) {
      notice((e as Error).message)
    }
  }
  const rows = report ? [...report.rows] : []
  if (seller) rows.sort((a, b) => (b.gap ?? -1) - (a.gap ?? -1))
  return (
    <>
      <Title title={seller ? 'Seller dashboard' : 'Market analytics'}>
        <a className="button primary" href={prefix + path + '&export=true'}>
          <Download size={16} /> Export CSV
        </a>
      </Title>
      <div className="row panel wrap pad">
        <Dates filters={filters} set={set} />
        <select aria-label="Category" value={category} onChange={(e) => choose(e.target.value)}>
          <option value="">All categories</option>
          {facets.data?.category.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
        <select aria-label="Store" value={provider} onChange={(e) => select(e.target.value)}>
          <option value="">All marketplaces</option>
          <option value="amazon">Amazon.in</option>
          <option value="flipkart">Flipkart</option>
        </select>
        <label className="row">
          <input type="checkbox" checked={tracked} onChange={(e) => track(e.target.checked)} />
          Tracked only
        </label>
        {category && report && (
          <button aria-pressed={following} onClick={toggleCategory}>
            {following ? 'Unfollow category' : 'Follow category'}
          </button>
        )}
      </div>
      {!!report?.followed.length && (
        <div className="row wrap">
          <b>Following</b>
          {report.followed.map((c) => (
            <button key={c} className={category === c ? 'primary' : ''} onClick={() => choose(c)}>
              {c}
            </button>
          ))}
        </div>
      )}
      {!report ? (
        <Load {...state} />
      ) : !rows.length ? (
        <Empty>No observations in this range.</Empty>
      ) : (
        <>
          <Summary data={report} personal />
          <div className="grid">
            <section className="panel pad">
              <h2>Category averages</h2>
              <Bars
                price
                values={Object.fromEntries(
                  Object.entries(report.categories).map(([k, v]) => [k, v.mean ?? 0]),
                )}
              />
              {Object.entries(report.categories).map(([k, v]) => (
                <p key={k}>
                  {k} · {money(v.low)} – {money(v.high)}
                </p>
              ))}
            </section>
            <section className="panel pad">
              <h2>Discounts by listing</h2>
              <Bars values={report.discounts} />
            </section>
            <section className="panel pad">
              <h2>Availability</h2>
              <Bars values={report.stocks} />
            </section>
          </div>
          <div className="columns">
            <section className="panel pad">
              <h2>Daily mean price</h2>
              <div className="bars">
                <Bars
                  price
                  values={Object.fromEntries(report.daily.map((d) => [d.label, d.price]))}
                />
              </div>
            </section>
            <section className="panel pad">
              <h2>Largest drops</h2>
              <Drops items={report.drops.slice(0, 5)} />
            </section>
          </div>
          <section className="panel">
            <div className="pad">
              <h2>{seller ? 'Largest pricing gaps' : 'Listing statistics'}</h2>
              <small>
                Last observation within the range. Volatility is the population standard deviation
                in ₹. A gap requires two priced listings.
              </small>
            </div>
            <Rows items={rows} />
          </section>
        </>
      )}
    </>
  )
}
