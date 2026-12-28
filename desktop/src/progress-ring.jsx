import React from 'react'

export function ProgressRing({ fraction, compact = true, children }) {
  return (
    <svg viewBox="-84 -84 168 168" fill="none" aria-hidden="true">
      <circle r="73" stroke="var(--track)" strokeWidth={compact ? 7 : 3} />
      {fraction > 0 && (
        <circle
          r="73"
          stroke="currentColor"
          strokeWidth={compact ? 7 : 3}
          strokeLinecap="round"
          transform="rotate(-90)"
          pathLength="100"
          strokeDasharray={`${fraction * 100} 100`}
        />
      )}
      {children}
    </svg>
  )
}
