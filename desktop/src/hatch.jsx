import React, { useEffect, useState } from 'react'
import './hatch.css'

// Keep the action swap independent of worker updates and of the once-a-second dial.
export function useHatchWait(timer) {
  const end = (timer?.ready ?? 0) * 1000
  const waiting = end > Date.now()
  const [, refresh] = useState(0)
  useEffect(() => {
    if (!waiting) return
    const wake = () => refresh(Date.now())
    const handle = setTimeout(wake, end - Date.now() + 20)
    document.addEventListener('visibilitychange', wake)
    return () => {
      clearTimeout(handle)
      document.removeEventListener('visibilitychange', wake)
    }
  }, [end, waiting])
  return waiting
}

function EggMark() {
  return (
    <g fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinejoin="round">
      <path d="M0-24C-10-24-19-5-19 5a19 19 0 0 0 38 0C19-5 10-24 0-24Z" />
      <path d="M-18 7q18 13 36 0M-16 14q16 10 32 0" strokeWidth="1.7" />
      <path d="M0-15Q1-4 10-3 1-2 0 9-1-2-10-3-1-4 0-15Z" fill="currentColor" stroke="none" />
    </g>
  )
}

export function HatchClock({ timer, compact = false }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const tick = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(tick)
  }, [])
  const { checked, ready } = timer
  const left = Math.ceil(ready - now / 1000)
  if (left <= 0) return null
  // The clock measures the observed wait. Membership and reset items can change the total.
  const remaining = Math.min(1, left / Math.max(1, ready - checked))
  const minutes = Math.ceil(left / 60)
  const short =
    left < 60
      ? left + 's'
      : minutes < 60
        ? minutes + 'm'
        : Math.floor(minutes / 60) + 'h ' + (minutes % 60) + 'm'
  const digits = [Math.floor(left / 3600), Math.floor(left / 60) % 60, left % 60]
    .map((n) => String(n).padStart(2, '0'))
    .join(':')
  const finish = new Date(ready * 1000)
  const sameDay = finish.toDateString() === new Date(now).toDateString()
  const when = finish.toLocaleString('en-US', {
    weekday: sameDay ? undefined : 'short',
    hour: 'numeric',
    minute: '2-digit',
  })
  return (
    <span
      className={compact ? 'hatchClock mini' : 'hatchClock full'}
      role="timer"
      aria-label={`Hatching cooldown, ${digits} remaining. Ready around ${when}.`}
    >
      <span className="hatchFace">
        <svg viewBox="-84 -84 168 168" fill="none" aria-hidden="true">
          <circle r="73" stroke="var(--track)" strokeWidth={compact ? 7 : 3} />
          <circle
            r="73"
            stroke="currentColor"
            strokeWidth={compact ? 7 : 3}
            strokeLinecap="round"
            transform="rotate(-90)"
            pathLength="100"
            strokeDasharray={`${remaining * 100} 100`}
          />
          {!compact && (
            <>
              {Array.from({ length: 60 }, (_, i) => (
                <path
                  key={i}
                  transform={`rotate(${i * 6})`}
                  stroke="currentColor"
                  d={i % 5 ? 'M0 -66v2' : 'M0 -66v5'}
                  opacity={i % 5 ? 0.28 : 0.7}
                />
              ))}
              <path
                fill="currentColor"
                d="M0-7Q1-1 6 0Q1 1 0 7Q-1 1-6 0Q-1-1 0-7Z"
                transform={`rotate(${remaining * 360}) translate(0 -73)`}
              />
              <path stroke="currentColor" opacity=".55" d="M-28 37h21m14 0h21" />
              <path fill="currentColor" d="m0 33 3 4-3 4-3-4Z" />
            </>
          )}
          <g transform={compact ? 'scale(2.1)' : 'translate(0 -35) scale(.67)'}>
            <EggMark />
            {!compact && (
              <path
                className="hatchStars"
                fill="currentColor"
                d="m-29-9 2 6 5 2-5 2-2 6-2-6-5-2 5-2Zm56-8 1.5 4.5L33-11l-4.5 1.5L27-5l-1.5-4.5L21-11l4.5-1.5ZM34 5l1 3 3 1-3 1-1 3-1-3-3-1 3-1Z"
              />
            )}
          </g>
        </svg>
        {!compact && (
          <span className="hatchTime">
            <b>{digits}</b>
            <span>Cooldown</span>
          </span>
        )}
      </span>
      {compact ? (
        <span className="hatchShort">
          <small>Hatch in</small>
          <b>{short}</b>
        </span>
      ) : (
        <span className="hatchDeadline">
          Hatching slot opens {sameDay ? 'at ' : ''}
          {when}
        </span>
      )}
    </span>
  )
}
