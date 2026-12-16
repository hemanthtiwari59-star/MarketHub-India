import { useId, useState } from 'react'
import { Package } from 'lucide-react'

type Props = {
  art?: string
  image?: string | null
  offers?: { image: string | null }[]
  large?: boolean
}
export function Thumb({ art, image, offers, large }: Props) {
  const id = useId().replaceAll(':', '')
  const [failed, fail] = useState<string[]>([])
  const src = [image, ...(offers || []).map((o) => o.image)].find((s) => s && !failed.includes(s))
  const black = 'url(#' + id + 'b)',
    metal = 'url(#' + id + 'm)',
    blue = 'url(#' + id + 's)'
  return (
    <div aria-hidden className={'thumb ' + (large ? 'large' : '')}>
      {src ? (
        <img
          key={src}
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          src={src}
          onError={() => fail((previous) => [...previous, src])}
          alt=""
        />
      ) : !art ? (
        <Package />
      ) : (
        <svg viewBox="0 0 100 100">
          <defs>
            <linearGradient id={id + 'b'} x2=".86" y2="1">
              <stop stopColor="#10141c" />
              <stop offset=".28" stopColor="#525868" />
              <stop offset=".66" stopColor="#1a202a" />
              <stop offset="1" stopColor="#080c13" />
            </linearGradient>
            <linearGradient id={id + 'm'} x2="1" y2=".25">
              <stop stopColor="#939ba8" />
              <stop offset=".4" stopColor="#f6f7fc" />
              <stop offset="1" stopColor="#929ba9" />
            </linearGradient>
            <linearGradient id={id + 's'} x2=".2" y2="1">
              <stop stopColor="#94e3ff" />
              <stop offset=".38" stopColor="#3282dc" />
              <stop offset=".6" stopColor="#4633b4" />
              <stop offset="1" stopColor="#141632" />
            </linearGradient>
          </defs>
          {art === 'headset' ? (
            <g transform="rotate(-16 50 50)">
              <path
                d="M15 62 Q7 11 50 11 Q93 11 85 62"
                stroke={black}
                strokeWidth="11"
                fill="none"
              />
              <path
                d="M15 59 Q10 9 50 9 Q89 9 85 59"
                stroke="#747780"
                strokeWidth="2"
                fill="none"
              />
              {[0, 1].map((i) => (
                <g key={i} transform={i ? 'translate(100 0) scale(-1 1)' : ''}>
                  <rect x="11" y="44" width="10" height="25" rx="4" fill={metal} />
                  <g transform="rotate(-17 24 67)">
                    <rect x="10" y="48" width="27" height="42" rx="13" fill={black} />
                    <rect
                      x="23"
                      y="46"
                      width="15"
                      height="45"
                      rx="7"
                      fill={black}
                      stroke="#11151e"
                    />
                    <ellipse cx="15" cy="68" rx="9" ry="16" fill={black} stroke="#646772" />
                  </g>
                </g>
              ))}
            </g>
          ) : art === 'phone' ? (
            <g transform="rotate(9 50 50)">
              <rect x="19" y="13" width="42" height="78" rx="9" fill="#738ba6" stroke="#364862" />
              {[
                [30, 24],
                [30, 38],
                [42, 31],
              ].map(([cx, cy]) => (
                <circle
                  key={cy}
                  cx={cx}
                  cy={cy}
                  r="6"
                  fill={black}
                  stroke="#bccde6"
                  strokeWidth="2"
                />
              ))}
              <rect
                x="45"
                y="7"
                width="40"
                height="80"
                rx="8"
                fill={blue}
                stroke="#111723"
                strokeWidth="3"
              />
              <path d="M46 50Q67 25 84 30Q58 42 46 75" fill="#b2efff" opacity=".68" />
              <rect x="58" y="10" width="14" height="4" rx="2" />
            </g>
          ) : art === 'watch' ? (
            <g transform="rotate(24 50 50)">
              <rect x="32" y="2" width="36" height="96" rx="12" fill={black} />
              <rect
                x="22"
                y="20"
                width="56"
                height="60"
                rx="17"
                fill="#0e1119"
                stroke={metal}
                strokeWidth="5"
              />
              <rect x="79" y="35" width="5" height="12" rx="2" fill={black} />
              {['#f57040', '#9aec66', '#44d5ff'].map((c, i) => (
                <circle
                  key={c}
                  cx="50"
                  cy="50"
                  r={20 - i * 5}
                  stroke={c}
                  strokeWidth="4"
                  fill="none"
                  strokeDasharray={99 - 26 * i + ' 55'}
                />
              ))}
              <path d="M41 42L50 50L65 39" stroke="white" strokeWidth="3" fill="none" />
            </g>
          ) : art === 'laptop' ? (
            <g>
              <rect x="11" y="18" width="78" height="55" rx="4" fill={black} />
              <rect x="14" y="21" width="72" height="48" rx="2" fill={blue} />
              <path d="M14 58Q38 17 86 43Q50 38 22 69H14" fill="#f9a7dc" opacity=".8" />
              <path d="M11 73H89L99 81Q98 85 91 85H9Q2 85 1 81Z" fill={metal} />
              <path d="M1 81H99" stroke="#576379" />
            </g>
          ) : art === 'buds' ? (
            <g>
              <rect x="13" y="43" width="74" height="44" rx="19" stroke="#adb7c6" fill={metal} />
              <path d="M15 58H85" stroke="#85919f" />
              <circle cx="50" cy="67" r="2" fill="#179c72" />
              {[0, 1].map((i) => (
                <g key={i} transform={i ? 'translate(100 0) scale(-1 1)' : ''}>
                  <rect x="28" y="19" width="12" height="34" rx="6" fill={metal} />
                  <ellipse cx="30" cy="23" rx="16" ry="13" fill={metal} />
                  <ellipse cx="20" cy="23" rx="5" ry="8" fill={black} />
                </g>
              ))}
            </g>
          ) : (
            <g>
              <path d="M10 30H38L44 19H69L74 30H92V80H10Z" fill={black} />
              <rect x="6" y="27" width="23" height="55" rx="6" fill={black} />
              <circle cx="57" cy="56" r="27" fill={black} stroke={metal} strokeWidth="3" />
              <circle cx="57" cy="56" r="16" fill={blue} stroke="#080b16" strokeWidth="6" />
              <circle cx="51" cy="50" r="4" fill="white" opacity=".6" />
            </g>
          )}
        </svg>
      )}
    </div>
  )
}
