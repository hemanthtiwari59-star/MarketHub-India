import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { AlertCircle, ArrowDownRight, ArrowUpRight, PackageOpen, X } from 'lucide-react'
import { query } from '../logic'
export { currency as money, dateIN as stamp, range, snapshot, query, segments } from '../logic'

export type Role = 'buyer' | 'seller' | 'analyst' | 'admin'
export type User = {
  id: number
  name: string
  role: Role
  email: string
  mail: number
  verified: number
  active: number
}
export type Session = {
  user: User | null
  demo: boolean
  smtp: boolean
  unread: number
  search1api: boolean
  discovery: boolean
}
export type Watch = {
  saved: boolean
  tracking: boolean
  label: string
  target: number | null
  drop_pct: number | null
  low: boolean
  restock: boolean
}
export type Offer = {
  provider: string
  price: number | null
  mrp: number | null
  stock: string
  rating: number | null
  reviews: number | null
  previous: number | null
  discount: number | null
  image: string | null
  url: string | null
  at: number
  sku: string
  title: string
}
export type Product = {
  id: number
  title: string
  model: string
  variant: string
  art: string
  category: string
  brand: string
  region: string
  offers: Offer[]
  best: number | null
  gap: number | null
  floor: number | null
  watch: Watch | null
}
export type Metrics = {
  mean: number | null
  low: number | null
  high: number | null
  pct: number | null
  volatility: number | null
  change: number | null
  samples: number
}
export type Point = { label: string; price: number | null; at: number; stock: string }
export type Series = Metrics & {
  firstAt: number | null
  lastAt: number | null
  points: Point[]
  provider: string
}
export type Item = Metrics & {
  id: number
  title: string
  variant: string
  art: string
  image: string
  price: number | null
  category: string
  provider: string
  at: number
  discount: number | null
  gap: number | null
  stock: string
  atLow: boolean
}
export type Report = {
  products: number
  average: number | null
  tracked: number
  lows: number
  dropCount: number
  rows: Item[]
  drops: Item[]
  categories: Record<string, Metrics>
  discounts: Record<string, number>
  stocks: Record<string, number>
  daily: { label: string; price: number }[]
}
export type Results = { items: Product[]; total: number; page: number }
export type Filters = Record<string, string>
export type Lookup = {
  q: string
  amazonPage?: number
  pending?: boolean
  message?: string
  stores?: Record<string, string>
}
export type Actions = {
  session: Session
  refresh: () => void
  notice: (s: string) => void
  version: number
  searchProducts: (route: string, filters: Filters, amazonPage?: number) => void
  lookup?: Lookup
}
export const prefix = '/api/v1'
export const store = (code: string) => (code === 'amazon' ? 'Amazon.in' : 'Flipkart')
export const stocks: Record<string, string> = {
  in: 'In stock',
  out: 'Out of stock',
  unknown: 'Stock unknown',
}
export const href = (route: string, params: Filters = {}) =>
  '#/' + route + (Object.keys(params).length ? '?' + query(params) : '')
export const go = (route: string, params?: Filters) => {
  location.hash = href(route, params)
}

export async function api<T>(path: string, data?: unknown, method = 'POST'): Promise<T> {
  const response = await fetch(
    prefix + path,
    data === undefined
      ? {}
      : {
          method,
          headers: { 'Content-Type': 'application/json', 'X-Market': '1' },
          body: JSON.stringify(data),
        },
  )
  const result = await response.json()
  if (!response.ok) throw new Error(result.error || 'Request failed')
  return result
}

export function useData<T>(path: string, version = 0) {
  const [state, set] = useState<{ path: string; data?: T; error?: string }>({ path })
  const [tick, retry] = useState(0)
  useEffect(() => {
    let active = true
    if (path)
      api<T>(path)
        .then((data) => {
          if (active) set({ path, data })
        })
        .catch((e) => {
          if (active) set({ path, error: e.message })
        })
    return () => {
      active = false
    }
  }, [path, tick, version])
  const reload = useCallback(() => retry((t) => t + 1), [])
  return {
    data: state.path === path ? state.data : undefined,
    error: state.path === path ? state.error : undefined,
    retry: reload,
  }
}

export function Load({ error, retry }: { error?: string; retry: () => void }) {
  return error ? (
    <div className="empty" role="alert">
      <AlertCircle />
      {error}
      <button onClick={retry}>Try again</button>
    </div>
  ) : (
    <div className="skeleton" role="status" aria-label="Loading" />
  )
}
export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="empty">
      <PackageOpen />
      {children}
    </div>
  )
}
export function Title({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="title">
      <h1>{title}</h1>
      <div className="row wrap">{children}</div>
    </div>
  )
}
export function Delta({ value }: { value: number | null }) {
  if (value == null) return <span className="muted">—</span>
  return (
    <span className={'delta ' + (value > 0 ? 'up' : value === 0 ? 'flat' : '')}>
      {value < 0 ? <ArrowDownRight size={15} /> : value > 0 ? <ArrowUpRight size={15} /> : null}
      {Math.abs(value).toFixed(1)}%
    </span>
  )
}
export function Close({ onClick }: { onClick: () => void }) {
  return (
    <button className="icon" aria-label="Close" onClick={onClick}>
      <X />
    </button>
  )
}
export function Pages({
  page,
  size,
  total,
  select,
}: {
  page: number
  size: number
  total: number
  select: (n: number) => void
}) {
  return total > size ? (
    <div className="row center pad">
      <button disabled={page <= 1} onClick={() => select(page - 1)}>
        Previous
      </button>
      {page} / {Math.ceil(total / size)}
      <button disabled={page * size >= total} onClick={() => select(page + 1)}>
        Next
      </button>
    </div>
  ) : null
}

export function confirmAction(title: string, message: string, action: string) {
  return new Promise<boolean>((resolve) => {
    const dialog = document.createElement('dialog')
    dialog.className = 'panel pad confirm'
    dialog.setAttribute('aria-labelledby', 'confirm-title')
    const heading = document.createElement('h2')
    heading.id = 'confirm-title'
    heading.textContent = title
    const body = document.createElement('p')
    body.textContent = message
    const controls = document.createElement('div')
    controls.className = 'row'
    const cancel = document.createElement('button')
    cancel.textContent = 'Cancel'
    cancel.onclick = () => dialog.close('cancel')
    const proceed = document.createElement('button')
    proceed.className = 'primary'
    proceed.textContent = action
    proceed.onclick = () => dialog.close('yes')
    controls.append(cancel, proceed)
    dialog.append(heading, body, controls)
    dialog.onclose = () => {
      dialog.remove()
      resolve(dialog.returnValue === 'yes')
    }
    document.body.append(dialog)
    dialog.showModal()
  })
}
