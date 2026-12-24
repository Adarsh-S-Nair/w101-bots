import React from 'react'

// Shared metal rim and enamel. Each instance needs unique paint IDs.
export function Medallion({ enamel, face, children, className }) {
  const id = React.useId()
  return (
    <svg
      className={className}
      viewBox="0 0 64 64"
      aria-hidden="true"
      strokeLinejoin="round"
      strokeLinecap="round"
    >
      <defs>
        <linearGradient id={id + 'rim'} x2="30%" y2="100%">
          <stop stopColor="#fff4a2" />
          <stop offset=".28" stopColor="#ffc953" />
          <stop offset=".54" stopColor="#8b4818" />
          <stop offset=".82" stopColor="#ffdc64" />
          <stop offset="1" stopColor="#b57725" />
        </linearGradient>
        <radialGradient id={id + 'enamel'} cx=".38" cy=".32" r=".68">
          <stop stopColor={enamel[0]} />
          <stop offset=".72" stopColor={enamel[1]} />
          <stop offset="1" stopColor={enamel[2]} />
        </radialGradient>
        <linearGradient id={id + 'face'} x2="25%" y2="100%">
          <stop stopColor={face[0]} />
          <stop offset=".45" stopColor={face[1]} />
          <stop offset="1" stopColor={face[2]} />
        </linearGradient>
      </defs>
      <circle cx="32" cy="32" r="30.5" fill={`url(#${id}rim)`} stroke="#341f12" strokeWidth="2" />
      <circle cx="32" cy="32" r="25.5" fill={`url(#${id}enamel)`} stroke="#251710" strokeWidth="3" />
      <path d="M9 17Q16 6 29 4" fill="none" stroke="#fff9ce" strokeWidth="2" />
      <g fill={`url(#${id}face)`}>{children}</g>
      {className === 'emblem' && (
        <circle
          className="rimSweep"
          cx="32"
          cy="32"
          r="28.5"
          pathLength="100"
          transform="rotate(-90 32 32)"
        />
      )}
    </svg>
  )
}

export function CurrencyIcon({ currency }) {
  const gold = currency === 'gold'
  return (
    <Medallion
      enamel={gold ? ['#fff19c', '#e29013', '#7d3908'] : ['#3e9ddb', '#11538e', '#0a2243']}
      face={gold ? ['#dc9652', '#994b27', '#522119'] : ['#b5ff76', '#4cde34', '#08833e']}
    >
      {gold ? (
        <g stroke="#47200c" strokeWidth="2.5">
          <path d="M14 25Q9 20 13 17L21 12Q26 10 26 18C39 16 44 29 36 40C28 52 9 49 10 36Q10 30 14 25Z" />
          <path d="M15 25L26 18M15 28L28 20" strokeWidth="3" />
          <path d="M15 26L27 19" stroke="#f5c16c" strokeWidth="2" />
          <path d="M14 36Q14 32 18 30M15 19L18 17" fill="none" stroke="#fdc583" strokeWidth="3" />
          <ellipse
            cx="32"
            cy="36"
            rx="8"
            ry="11"
            transform="rotate(35 32 36)"
            fill="#37160a"
            stroke="#66321b"
          />
          <g fill="#ffcc22" stroke="#804006" strokeWidth="2">
            <ellipse cx="32" cy="36" rx="7" ry="4" transform="rotate(-36 32 36)" />
            <ellipse cx="44" cy="37" rx="8" ry="4" />
            <ellipse cx="43" cy="33" rx="8" ry="4" />
            <ellipse cx="28" cy="46" rx="8" ry="4" />
            <ellipse cx="39" cy="46" rx="8" ry="4" />
            <ellipse cx="38" cy="42" rx="8" ry="4" />
          </g>
          <path d="M39 32L44 31M33 42L38 40M23 45L26 44" stroke="#fff8a1" strokeWidth="2.5" />
          <path d="M44 14L46 19L51 21L46 23L44 28L42 23L37 21L42 19Z" fill="#fffad8" stroke="none" />
        </g>
      ) : (
        <g stroke="#052d1b" strokeWidth="3">
          <path d="M19 23L15 13L25 17L32 10L39 17L49 13L45 23Z" />
          <path d="M48 33H38V30H30Q26 30 26 35V39Q26 43 30 43H38V39H48V49H43Q39 52 31 52C20 52 15 45 15 37S20 21 32 21H48Z" />
          <path
            d="M19 34Q21 25 32 25H44M19 16L22 20M29 18L32 15"
            fill="none"
            stroke="#c4ff9b"
            strokeWidth="2.5"
          />
        </g>
      )}
    </Medallion>
  )
}

export function Balances({ saved }) {
  const timestamp = saved?.seen
    ? 'Saved ' +
      new Date(saved.seen * 1000).toLocaleString('en-US', {
        month: 'short',
        day: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
      })
    : 'Use Save & Exit to record your balances'
  return (
    <div className="balances" role="group" aria-label={timestamp}>
      {['gold', 'crowns'].map((key) => (
        <div
          className="currency"
          key={key}
          aria-description={
            key === 'gold' && saved?.gold_max
              ? timestamp + ' · Gold cap ' + saved.gold_max.toLocaleString()
              : timestamp
          }
        >
          <CurrencyIcon currency={key} />
          <div>
            <small>{key === 'gold' ? 'Gold' : 'Crowns'}</small>
            <strong>{saved?.[key]?.toLocaleString() ?? '—'}</strong>
          </div>
        </div>
      ))}
    </div>
  )
}
