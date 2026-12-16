import { useState, useEffect } from 'react'
import {
  ArrowRight,
  Boxes,
  IndianRupee,
  TrendingDown,
  BadgePercent,
  CalendarDays,
} from 'lucide-react'
import { Thumb } from './art'
import { axisBounds } from '../logic'
import {
  Delta,
  Empty,
  Load,
  Title,
  href,
  money,
  query,
  range,
  segments,
  stamp,
  store,
  useData,
  type Actions,
  type Filters,
  type Item,
  type Point,
  type Report,
  type Results,
  type Series,
} from './ui'

export function Dates({ filters, set }: { filters: Filters; set: (f: Filters) => void }) {
  const [custom, show] = useState(false)
  const [draft, edit] = useState(filters)
  const invalid =
    !draft.start ||
    !draft.end ||
    draft.start > draft.end ||
    draft.end > range(1, Date.now()).end ||
    draft.start < '2000-01-01' ||
    Date.parse(draft.end) - Date.parse(draft.start) > 365 * 86400000
  return (
    <>
      <label className="date row">
        <CalendarDays size={16} />
        <select
          aria-label="Date range"
          defaultValue="30"
          onChange={(e) => {
            show(e.target.value === 'custom')
            edit(filters)
            if (e.target.value !== 'custom') set(range(+e.target.value, Date.now()))
          }}
        >
          {[7, 30, 90, 365].map((n) => (
            <option key={n} value={n}>
              Last {n} days
            </option>
          ))}
          <option value="custom">Custom range</option>
        </select>
      </label>
      {custom &&
        (['start', 'end'] as const).map((key) => (
          <input
            key={key}
            aria-label={key}
            type="date"
            value={draft[key]}
            min="2000-01-01"
            max={range(1, Date.now()).end}
            onChange={(e) => {
              const next = { ...draft, [key]: e.target.value }
              edit(next)
              if (
                next.start >= '2000-01-01' &&
                next.end <= range(1, Date.now()).end &&
                next.start <= next.end &&
                Date.parse(next.end) - Date.parse(next.start) <= 365 * 86400000
              )
                set({ ...filters, start: next.start, end: next.end })
            }}
          />
        ))}
      {custom && invalid && (
        <small role="alert">
          Choose dates in order, up to 366 days through today. Showing the last valid range.
        </small>
      )}
    </>
  )
}

const colors = ['#6454e9', '#10a895']
function Plot({ lines, group, filters }: { lines: Series[]; group: string; filters: Filters }) {
  const [cursor, set] = useState<number | null>(null)
  const points = lines.flatMap((s) => s.points)
  const prices = points.flatMap((p) => (p.price == null ? [] : [p.price]))
  const starts = lines.flatMap((s) => (s.firstAt ? [s.firstAt] : []))
  const ends = lines.flatMap((s) => (s.lastAt ? [s.lastAt] : []))
  if (!prices.length)
    return (
      <Empty>
        <div>
          {points.length
            ? 'No in-stock closing prices for this period.'
            : 'No prices recorded in this date range.'}
          {starts.length > 0 && (
            <small>
              Recorded history · {stamp(Math.min(...starts))} to {stamp(Math.max(...ends))} IST
            </small>
          )}
        </div>
      </Empty>
    )
  const dates = [...new Set(points.map((p) => p.label))].sort()
  const first = Date.parse(filters.start),
    span = Date.parse(filters.end) - first
  const count = Math.min(4, Math.round(span / 86400000))
  const ticks = Array.from({ length: count + 1 }, (_, i) =>
    new Date(first + 86400000 * Math.round((i * span) / 86400000 / (count || 1)))
      .toISOString()
      .slice(0, 10),
  )
  const sparse = lines.every((s) => s.points.filter((p) => p.price != null).length <= 1)
  const min = Math.min(...prices),
    max = Math.max(...prices)
  const { base, step } = axisBounds(min, max)
  const x = (label: string) =>
    span ? 8 + (584 * Math.max(0, Date.parse(label) - first)) / span : 300
  const y = (price: number) => 216 - (200 * (price - base)) / (step * 5)
  const position = (p: Point) => x(p.label) + ',' + y(p.price!)
  const nearest = (px: number) =>
    dates.reduce((a, b) => (Math.abs(x(a) - px) < Math.abs(x(b) - px) ? a : b))
  const label = cursor == null ? null : nearest(cursor)
  const target = label ? x(label) : 0
  const format = (s: string) =>
    new Intl.DateTimeFormat('en-IN', {
      day: 'numeric',
      month: 'short',
      timeZone: 'Asia/Kolkata',
    }).format(new Date(s))
  return (
    <>
      <div className="legend row wrap">
        {lines.map((s, i) => {
          const priced = s.points.filter((p) => p.price != null)
          const latest = priced[priced.length - 1]
          return (
            <span key={s.provider}>
              <i style={{ background: colors[i] }} />
              {store(s.provider)} <b>{money(latest?.price)}</b>
              {latest && <> · {stamp(latest.at)} IST</>}
            </span>
          )
        })}
      </div>
      <div className="plot">
        <div className="axis">
          {[5, 4, 3, 2, 1, 0].map((n) => (
            <span key={n}>{money(Math.round((base + n * step) * 100) / 100)}</span>
          ))}
        </div>
        <div
          className="graph"
          role="slider"
          aria-label="Observation dates, use arrow keys"
          tabIndex={0}
          aria-valuemin={1}
          aria-valuemax={dates.length}
          aria-valuenow={label ? dates.indexOf(label) + 1 : 1}
          onFocus={() => set(8)}
          onBlur={() => set(null)}
          onKeyDown={(e) => {
            if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
              e.preventDefault()
              const n = dates.indexOf(label || dates[0]) + (e.key === 'ArrowRight' ? 1 : -1)
              set(x(dates[Math.min(dates.length - 1, Math.max(0, n))]))
            }
          }}
          onPointerMove={(e) => {
            const box = e.currentTarget.getBoundingClientRect()
            set((600 * (e.clientX - box.left)) / box.width)
          }}
          onPointerLeave={() => set(null)}
        >
          <svg viewBox="0 0 600 230" preserveAspectRatio="none" aria-hidden>
            {[0, 1, 2, 3, 4, 5].map((n) => (
              <path
                key={n}
                d={'M0 ' + (16 + n * 40) + ' H600'}
                stroke="#e3e6ef"
                strokeDasharray="4 5"
              />
            ))}
            {lines.map((line, i) => (
              <g key={line.provider}>
                <defs>
                  <linearGradient x1="0" x2="0" y1="0" y2="1" id={'glow' + i}>
                    <stop stopColor={colors[i]} stopOpacity=".17" />
                    <stop offset="1" stopColor={colors[i]} stopOpacity=".01" />
                  </linearGradient>
                </defs>
                {(segments(line.points, group) as Point[][]).map((part, j) => {
                  const d = 'M' + part.map(position).join(' L')
                  const last = part[part.length - 1]
                  return (
                    <g key={j}>
                      <path
                        d={d + ' V216 H' + x(part[0].label) + 'Z'}
                        fill={'url(#glow' + i + ')'}
                      />
                      <path
                        d={d}
                        fill="none"
                        stroke={colors[i]}
                        strokeWidth="2.6"
                        vectorEffect="non-scaling-stroke"
                        strokeLinejoin="round"
                        strokeLinecap="round"
                      />
                      <circle
                        cx={x(last.label)}
                        cy={y(last.price!)}
                        r={part.length === 1 ? 6 : 4}
                        fill={colors[i]}
                        stroke="white"
                        strokeWidth="1.6"
                      />
                    </g>
                  )
                })}
              </g>
            ))}
            {label && <path d={'M' + target + ' 6 V216'} stroke="#8890a5" strokeDasharray="3 3" />}
          </svg>
          <div className="ticks">
            {ticks.map((d) => (
              <span key={d} style={{ left: x(d) / 6 + '%' }}>
                {format(d)}
              </span>
            ))}
          </div>
          {label && (
            <div
              className="tooltip"
              role="status"
              style={
                target > 300 ? { right: (600 - target) / 6 + '%' } : { left: target / 6 + '%' }
              }
            >
              <strong>{group === 'day' ? format(label) : 'Period from ' + format(label)}</strong>
              {lines.map((s) => (
                <div key={s.provider}>
                  {store(s.provider)} {money(s.points.find((p) => p.label === label)?.price)}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
      <p className="history-note">
        {sparse
          ? 'Only one price point per store is available. A trend needs two priced periods for the same store.'
          : 'Gaps indicate periods with no priced observation.'}{' '}
        Only recorded prices are shown.{' '}
        {group !== 'day' && 'Each point is the final reading in its period.'}
      </p>
    </>
  )
}
export function History({
  id,
  filters,
  detail = false,
}: {
  id: number
  filters: Filters
  detail?: boolean
}) {
  const [group, set] = useState('day')
  const [revision, refresh] = useState(0)
  useEffect(() => {
    const timer = setInterval(() => {
      if (!document.hidden) refresh((n) => n + 1)
    }, 60000)
    return () => clearInterval(timer)
  }, [])
  const state = useData<Series[]>(
    '/products/' + id + '/history?' + query({ ...filters, group }),
    revision,
  )
  return (
    <>
      {detail && (
        <div className="row wrap between">
          <strong>Last observation in each period</strong>
          <select aria-label="Group history" value={group} onChange={(e) => set(e.target.value)}>
            <option value="day">Daily</option>
            <option value="week">Weekly</option>
            <option value="month">Monthly</option>
          </select>
        </div>
      )}
      {state.data ? (
        <>
          <Plot lines={state.data} group={group} filters={filters} />
          {detail && (
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    {[
                      'Store',
                      'Samples',
                      'Low',
                      'High',
                      'Average',
                      'Change',
                      'Change %',
                      'Volatility',
                    ].map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {state.data.map((s) => (
                    <tr key={s.provider}>
                      <td>{store(s.provider)}</td>
                      <td>{s.samples}</td>
                      <td>{money(s.low)}</td>
                      <td>{money(s.high)}</td>
                      <td>{money(s.mean)}</td>
                      <td>{money(s.change)}</td>
                      <td>
                        <Delta value={s.pct} />
                      </td>
                      <td>{money(s.volatility)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      ) : (
        <Load {...state} />
      )}
    </>
  )
}

export function Drops({ items }: { items: Item[] }) {
  if (!items.length) return <Empty>No price drops in this period.</Empty>
  return (
    <div>
      {items.map((row) => (
        <a className="drop" key={row.id + row.provider} href={href('product/' + row.id)}>
          <Thumb art={row.art} image={row.image} />
          <div className="grow">
            <b>{row.title}</b>
            <small>
              {store(row.provider)} · {money(row.price)}
            </small>
          </div>
          <Delta value={row.pct} />
        </a>
      ))}
    </div>
  )
}
export function Summary({ data, personal = false }: { data: Report; personal?: boolean }) {
  const cards = [
    {
      name: personal ? 'Tracked products' : 'Products',
      value: personal ? data.tracked : data.products,
      icon: Boxes,
    },
    { name: 'Average price', value: money(data.average), icon: IndianRupee },
    { name: 'Listings down', value: data.dropCount ?? data.drops.length, icon: TrendingDown },
    { name: 'Listings at low', value: data.lows, icon: BadgePercent },
  ]
  return (
    <div className="stats">
      {cards.map(({ name, value, icon: Icon }, i) => (
        <div className="panel stat" key={name}>
          <span className={'tile t' + i}>
            <Icon size={21} />
          </span>
          <div>
            <small>{name}</small>
            <strong>{value}</strong>
          </div>
        </div>
      ))}
    </div>
  )
}
export function Rows({ items }: { items: Item[] }) {
  if (!items.length) return <Empty>No observations match these filters.</Empty>
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            {[
              'Product',
              'Marketplace',
              'Listed price',
              'Change',
              'Price gap',
              'Discount',
              'Volatility',
              'Updated · IST',
            ].map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((r) => (
            <tr key={r.id + r.provider}>
              <td>
                <a className="row" href={href('product/' + r.id)}>
                  <Thumb art={r.art} image={r.image} />
                  <div>
                    <b>{r.title}</b>
                    <small>{r.variant}</small>
                  </div>
                </a>
              </td>
              <td>{store(r.provider)}</td>
              <td>
                <b>{r.stock === 'out' ? 'Out of stock' : money(r.price)}</b>
                {r.atLow && <small className="green">Recorded low</small>}
              </td>
              <td>
                <Delta value={r.price ? r.pct : null} />
              </td>
              <td>{money(r.gap)}</td>
              <td>{r.discount == null ? '—' : r.discount + '%'}</td>
              <td>{money(r.volatility)}</td>
              <td>{stamp(r.at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
export function Overview({ session, version }: Actions) {
  const [filters, set] = useState<Filters>(range(30, Date.now()))
  const [selected, select] = useState(0)
  const [all, show] = useState(false)
  const state = useData<Report>('/overview?' + query(filters), version)
  const products = useData<Results>('/products?size=50', version)
  const chosen = products.data?.items.find((p) => p.id === selected) || products.data?.items[0]
  const data = state.data
  return (
    <>
      <Title title={session.user ? 'My dashboard' : 'Market overview'}>
        <Dates filters={filters} set={set} />
        <a className="button primary" href={href('discover')}>
          Explore products <ArrowRight size={16} />
        </a>
      </Title>
      {!data ? (
        <Load {...state} />
      ) : (
        <>
          <Summary data={data} personal={!!session.user} />
          <div className="columns">
            <section className="panel pad trends">
              <div className="row wrap between">
                <h2>Price history</h2>
                {chosen && (
                  <label className="picker row">
                    <Thumb art={chosen.art} offers={chosen.offers} />
                    <select
                      aria-label="Chart product"
                      value={chosen.id}
                      onChange={(e) => select(+e.target.value)}
                    >
                      {products.data?.items.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.title}
                          {products.data?.items.some(
                            (other) => other.id !== p.id && other.title === p.title,
                          ) && p.variant
                            ? ' · ' + p.variant
                            : ''}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
              </div>
              {chosen ? (
                <History key={chosen.id} id={chosen.id} filters={filters} />
              ) : products.data ? (
                <Empty>No listed products yet.</Empty>
              ) : (
                <Load {...products} />
              )}
            </section>
            <section className="panel pad">
              <div className="row between">
                <h2>Biggest drops</h2>
                <TrendingDown size={19} className="green" />
              </div>
              <Drops items={data.drops} />
            </section>
          </div>
          <section className="panel">
            <div className="row between pad">
              <h2>Recently updated</h2>
              {data.rows.length > 5 && (
                <button className="text" onClick={() => show(!all)}>
                  {all ? 'Show less' : 'Show more'} <ArrowRight size={15} />
                </button>
              )}
            </div>
            <Rows items={data.rows.slice(0, all ? 10 : 5)} />
          </section>
        </>
      )}
    </>
  )
}
