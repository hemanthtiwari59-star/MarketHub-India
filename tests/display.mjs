import {
  axisBounds,
  query,
  currency,
  isoDay,
  range,
  snapshot,
  segments,
  cardTitle,
  cardSubtitle,
} from '../frontend/logic.js'
const checks = [
  [
    cardTitle('iPhone 16 128 GB: 5G Mobile Phone with Camera Control. Works with AirPods; Black'),
    'iPhone 16 (Black, 128 GB)',
  ],
  [
    cardTitle('iPhone 16 128 GB: Includes Apple Care; White'),
    'iPhone 16 128 GB: Includes Apple Care; White',
  ],
  [cardSubtitle('Apple iPhone 16 Plus (Black, 128 GB)', 'black 128gb', null), ''],
  [cardSubtitle('Phone (128 GB)', 'black 128gb', null), 'black 128gb'],
  [currency(125999), '₹1,25,999'],
  [currency(null), '—'],
  [currency(4.25), '₹4.25'],
  [isoDay(Date.UTC(2026, 0, 1, 18, 30)), '2026-01-02'],
  [range(7, Date.UTC(2026, 0, 3)), { start: '2025-12-28', end: '2026-01-03' }],
  [snapshot({ target: 90, low: 1 }, { tracking: true }).target, 90],
  [snapshot(null, { saved: true }).tracking, false],
  [
    segments(
      [
        { label: '2026-01-01', price: 1 },
        { label: '2026-01-03', price: 2 },
      ],
      'day',
    ).length,
    2,
  ],
  [
    segments(
      [
        { label: '2026-01-01', price: 1 },
        { label: '2026-01-02', price: null },
        { label: '2026-01-03', price: 2 },
      ],
      'day',
    ).length,
    2,
  ],
  [
    segments(
      [
        { label: '2026-01-01', price: 1 },
        { label: '2026-01-08', price: 2 },
      ],
      'week',
    ).length,
    1,
  ],
  [
    segments(
      [
        { label: '2026-02-01', price: 1 },
        { label: '2026-03-01', price: 2 },
      ],
      'month',
    ).length,
    1,
  ],
]
checks.push([
  query({ q: 'Phone & watch', provider: '', min: 0, stock: null }),
  'q=Phone+%26+watch&min=0',
])
for (const [min, max] of [
  [0.01, 0.01],
  [10, 10],
  [18420, 21459],
  [0.01, 1e8],
  [120, 120.01],
]) {
  const { base, step } = axisBounds(min, max)
  checks.push([base >= 0 && base <= min && base + 5 * step >= max && step > 0, true])
}
for (const [actual, expected] of checks) {
  if (JSON.stringify(actual) !== JSON.stringify(expected))
    throw new Error('Expected ' + JSON.stringify(expected) + ' got ' + JSON.stringify(actual))
}
console.log(checks.length + ' display and state checks passed')
