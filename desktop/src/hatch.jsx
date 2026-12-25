import React, { useEffect, useState } from 'react'
import { EggBadge } from './emblems'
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

export function HatchClock({ timer, compact = false }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const tick = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(tick)
  }, [])
  const { hours, ready } = timer
  const left = Math.ceil(ready - now / 1000)
  if (left <= 0) return null
  const remaining = Math.min(1, left / (hours * 3600))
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
      aria-label={`${hours}-hour hatching cooldown, ${digits} remaining. Ready around ${when}.`}
      aria-description={`${hours}-hour hatching cooldown · Ready around ${when}`}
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
        </svg>
        <EggBadge />
        {!compact && (
          <span className="hatchTime">
            <b>{digits}</b>
            <span>{hours}h cooldown</span>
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
