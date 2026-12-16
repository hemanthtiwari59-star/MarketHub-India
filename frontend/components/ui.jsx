import { useCallback, useEffect, useState } from 'react'
import { AlertCircle, ArrowDownRight, ArrowUpRight, PackageOpen, X } from 'lucide-react'
import { query } from '../logic'

export { currency as money, dateIN as stamp, range, snapshot, query, segments } from '../logic'

export const prefix = '/api/v1'
export const store = (code) => (code === 'amazon' ? 'Amazon.in' : 'Flipkart')
export const stocks = {
  in: 'In stock',
  out: 'Out of stock',
  unknown: 'Stock unknown',
}
export const href = (route, params = {}) =>
  '#/' + route + (Object.keys(params).length ? '?' + query(params) : '')
export const go = (route, params) => {
  location.hash = href(route, params)
}

export async function api(path, data, method = 'POST') {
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

export function useData(path, version = 0) {
  const [state, set] = useState({ path })
  const [tick, retry] = useState(0)
  useEffect(() => {
    let active = true
    if (path)
      api(path)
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

export function Load({ error, retry }) {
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

export function Empty({ children }) {
  return (
    <div className="empty">
      <PackageOpen />
      {children}
    </div>
  )
}

export function Title({ title, children }) {
  return (
    <div className="title">
      <h1>{title}</h1>
      <div className="row wrap">{children}</div>
    </div>
  )
}

export function Delta({ value }) {
  if (value == null) return <span className="muted">—</span>
  return (
    <span className={'delta ' + (value > 0 ? 'up' : value === 0 ? 'flat' : '')}>
      {value < 0 ? <ArrowDownRight size={15} /> : value > 0 ? <ArrowUpRight size={15} /> : null}
      {Math.abs(value).toFixed(1)}%
    </span>
  )
}

export function Close({ onClick }) {
  return (
    <button className="icon" aria-label="Close" onClick={onClick}>
      <X />
    </button>
  )
}

export function Pages({ page, size, total, select }) {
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

export function confirmAction(title, message, action) {
  return new Promise((resolve) => {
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
