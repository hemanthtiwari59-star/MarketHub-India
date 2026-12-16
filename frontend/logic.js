export const currency = (value) =>
  value == null
    ? '—'
    : new Intl.NumberFormat('en-IN', {
        style: 'currency',
        currency: 'INR',
        minimumFractionDigits: 0,
        maximumFractionDigits: 2,
      }).format(value)

export const dateIN = (value) =>
  new Intl.DateTimeFormat('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    timeZone: 'Asia/Kolkata',
  }).format(new Date(value))

export const isoDay = (ms) => new Date(ms + 19800000).toISOString().slice(0, 10)
export const range = (days, end) => ({
  start: isoDay(end - (days - 1) * 86400000),
  end: isoDay(end),
})

export function snapshot(watch, patch) {
  const w = { ...watch, ...patch }
  return {
    saved: !!w.saved,
    tracking: !!w.tracking,
    label: w.label || '',
    target: w.target ?? null,
    drop_pct: w.drop_pct ?? null,
    low: !!w.low,
    restock: !!w.restock,
  }
}

export function query(values) {
  const params = new URLSearchParams()
  for (const [key, val] of Object.entries(values)) {
    if (val !== '' && val != null) params.set(key, String(val))
  }
  return params.toString()
}

export function segments(points, group) {
  const chunks = []
  let prev = null
  for (const p of points) {
    if (p.price == null) {
      prev = null
      continue
    }
    const span = prev ? (Date.parse(p.label) - Date.parse(prev.label)) / 86400000 : Infinity
    const jump = group === 'week' ? 7 : group === 'month' ? 31 : 1
    if (!prev || span > jump) chunks.push([])
    chunks[chunks.length - 1].push(p)
    prev = p
  }
  return chunks
}

export function axisBounds(min, max) {
  const ideal = Math.max((max - min) / 4, max * 0.01, 0.01)
  const scale = 10 ** Math.floor(Math.log10(ideal))
  const step = Math.ceil(ideal / scale) * scale
  const base = Math.max(0, Math.floor(min / step) * step - (max - min < 2 * step ? step : 0))
  return { base, step }
}
/** @param {string} title */
export function cardTitle(title) {
  const phone = title.match(
    /^((?:Apple )?iPhone \d{1,2}e?(?: Pro Max| Plus| Pro| Mini| Air)?) (\d+ ?(?:GB|TB)): .+(?:; | [–—-] )([a-z ]{3,24})$/i,
  )
  if (
    !phone ||
    /\b(?:care|applecare|bundle|case|cover|renewed|refurbished|imported|unlocked)\b/i.test(title)
  )
    return title
  return phone[1] + ' (' + phone[3].trim() + ', ' + phone[2] + ')'
}

/** @param {string} title @param {string | null} variant @param {string | null} region */
export function cardSubtitle(title, variant, region) {
  /** @param {string} s */
  const words = (s) =>
    s
      .toLowerCase()
      .replace(/(\d)\s+(gb|tb)\b/g, '$1$2')
      .split(/[^a-z0-9]+/)
      .filter(Boolean)
  const present = new Set(words(title))
  const repeated =
    variant && words(variant).length > 0 && words(variant).every((w) => present.has(w))
  return [repeated ? '' : variant, region].filter(Boolean).join(' · ')
}
