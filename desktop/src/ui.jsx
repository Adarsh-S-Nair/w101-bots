import React, { useState, useEffect, useRef } from 'react'
import { ChevronDown, Check, Play, Activity, ArrowLeft, Copy, Plus } from 'lucide-react'
import { send } from './bridge'

export function Helmet({ size = 17, ...props }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.65"
      {...props}
    >
      <path d="M12 4Q12 0 5 2l2 3" />
      <path d="M4 12a8 8 0 0 1 16 0v7l-5 3v-8l4-2H5l4 2v8l-5-3Z" />
    </svg>
  )
}

const pages = ['Home', 'Trivia', 'Gardening', 'Farming', 'Pets', 'Gear']
// Keep the worker and saved settings key stable.
export const pageLabel = (name) => (name === 'Farming' ? 'PvE' : name)
const fmt = (seconds, hours = false) => {
  const t = Math.max(0, Math.ceil(seconds || 0))
  const values = [Math.floor(t / 60) % 60, t % 60]
  if (hours || t >= 3600) values.unshift(Math.floor(t / 3600))
  return values.map((x) => String(x).padStart(2, '0')).join(':')
}
const date = (stamp, options) => new Date(stamp).toLocaleString('en-US', options)
const prettyTime = {
  weekday: 'short',
  month: 'short',
  day: 'numeric',
  hour: 'numeric',
  minute: '2-digit',
}
const pad = (v) => String(v).padStart(2, '0')
const nav = (name) => send('select', name)

function Countdown({ end, compact = false }) {
  const [now, set] = useState(Date.now)
  useEffect(() => {
    const timer = setInterval(() => set(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  if (compact) {
    const minutes = Math.max(0, Math.ceil((end - now / 1000) / 60))
    const hours = Math.floor(minutes / 60)
    const rest = minutes % 60
    return (
      <span className="digits">
        {[hours && hours + 'h', rest && rest + 'm'].filter(Boolean).join(' ') || '0m'}
      </span>
    )
  }
  return <span className="digits">{fmt(end - now / 1000, true)}</span>
}

function Dropdown({ label, options, choose, extra, custom = false }) {
  const [open, set] = useState(false)
  const root = useRef()
  useEffect(() => {
    if (!open) return
    const close = (e) => {
      if (!root.current.contains(e.target)) set(false)
    }
    document.addEventListener('pointerdown', close)
    return () => document.removeEventListener('pointerdown', close)
  }, [open])
  return (
    <div
      ref={root}
      className={'dropdown ' + (custom ? 'field' : '')}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.stopPropagation()
          set(false)
        }
        if (['ArrowDown', 'ArrowUp'].includes(e.key)) {
          e.preventDefault()
          if (!open) return set(true)
          const opts = [...root.current.querySelectorAll('.menu button')]
          const i = opts.indexOf(document.activeElement)
          opts[(i + (e.key === 'ArrowDown' ? 1 : -1) + opts.length) % opts.length]?.focus()
        }
      }}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) set(false)
      }}
    >
      <button className="trigger" aria-expanded={open} onClick={() => set(!open)}>
        <span>{label}</span>
        <ChevronDown size={16} />
      </button>
      {open && (
        <div className="menu">
          {options.map((v, i) => (
            <button
              key={v}
              onClick={() => {
                choose(i)
                set(false)
              }}
            >
              {v === label ? <Check size={15} /> : <i />}
              <span>{v}</span>
            </button>
          ))}
          {extra && (
            <button
              className="add"
              onClick={() => {
                set(false)
                extra()
              }}
            >
              <Plus size={16} />
              New goal
            </button>
          )}
        </div>
      )}
    </div>
  )
}

function Ring({ fraction, tone, children, steps = 1 }) {
  const step = 100 / steps
  return (
    <div className={'ring ' + tone}>
      <svg viewBox="0 0 100 100" aria-hidden>
        {steps > 1 ? (
          Array.from({ length: steps }, (_, i) => (
            <circle
              key={i}
              className={i < Math.round(fraction * steps) ? 'filled' : undefined}
              pathLength="100"
              cx="50"
              cy="50"
              r="45"
              strokeDasharray={`${step * 0.88} 100`}
              strokeDashoffset={-step * (i + 0.06)}
              style={{ '--i': i }}
            />
          ))
        ) : (
          <>
            <circle cx="50" cy="50" r="45" />
            <circle
              className="arc"
              pathLength="100"
              cx="50"
              cy="50"
              r="45"
              style={{ strokeDashoffset: 100 - 100 * fraction }}
            />
          </>
        )}
      </svg>
      {children}
    </div>
  )
}

export function Spark({ x, y, size = 1, delay = 0 }) {
  return (
    <path
      className="spark"
      style={{ animationDelay: delay + 's' }}
      transform={`translate(${x} ${y}) scale(${size})`}
      d="M0-7Q1-1 6 0 1 1 0 7-1 1-6 0-1-1 0-7"
      fill="currentColor"
      stroke="none"
    />
  )
}

// A small, original celestial dial drawn with concentric rings and engraved ticks.
function Dial({ small = false }) {
  return (
    <svg className={'dial ' + (small ? 'small' : '')} aria-hidden viewBox="0 0 360 360" fill="none">
      <g className="dialFace" stroke="currentColor" strokeWidth=".85">
        {[65, 97, 112, 150, 155].map((r) => (
          <circle key={r} cx="180" cy="180" r={r} opacity=".42" />
        ))}
        <g className="orbit">
          {Array.from({ length: 96 }, (_, i) => (
            <path
              key={i}
              transform={'rotate(' + i * 3.75 + ' 180 180)'}
              d={'M180 34v' + (i % 4 === 0 ? 10 : 4)}
              opacity=".6"
            />
          ))}
          <path d="M180 43 317 180 180 317 43 180Z" opacity=".32" />
          {[0, 90, 180, 270].map((a) => (
            <path
              transform={'rotate(' + a + ' 180 180)'}
              key={a}
              fill="currentColor"
              d="m180 15 5 12-5 12-5-12Z"
            />
          ))}
        </g>
        <path
          d="M180 59 193 148 251 109 212 167 301 180 212 193 251 251 193 212 180 301 167 212 109 251 148 193 59 180 148 167 109 109 167 148Z"
          opacity=".75"
        />
        <path
          d="M180 92 191 169 268 180 191 191 180 268 169 191 92 180 169 169Z"
          fill="currentColor"
          opacity=".5"
        />
        <circle cx="180" cy="180" r="25" fill="var(--base)" />
        <path d="M188 165a16 16 0 1 0 7 23 16 16 0 0 1-7-23Z" fill="currentColor" />
      </g>
      {[
        [34, 76],
        [309, 114],
        [118, 51],
        [270, 53],
        [67, 158],
        [205, 113],
        [61, 243],
        [292, 240],
      ].map(([x, y], i) => (
        <Spark key={i} x={x} y={y} delay={i * -0.6} />
      ))}
    </svg>
  )
}

function Section({ name, back, children }) {
  return (
    <div className="section">
      <button
        className="backButton"
        aria-label={back ? 'Back' : 'Back to Home'}
        onClick={back ?? (() => nav('Home'))}
      >
        <ArrowLeft size={16} />
      </button>
      <h1>{name}</h1>
      <svg className="headingStars" aria-hidden="true" viewBox="0 0 21 22">
        <Spark x={6} y={13} size={0.88} />
        <Spark x={15} y={6} size={0.52} delay={-2.4} />
      </svg>
      <div className="grow" />
      {children}
    </div>
  )
}

function Tabs({ items, value, change, children, label = (item) => item }) {
  return (
    <div className="tabs">
      {items.map((item) => (
        <button aria-pressed={item === value} key={item} onClick={() => change(item)}>
          {label(item)}
        </button>
      ))}
      {children}
    </div>
  )
}

function Fold({ title, summary, children, icon, initial = false }) {
  const [open, set] = useState(initial)
  return (
    <div className={'fold ' + (open ? 'open' : '')}>
      <button
        className="foldButton"
        aria-expanded={open}
        onClick={(e) => {
          const el = e.currentTarget
          if (!open) setTimeout(() => el.scrollIntoView({ block: 'start' }), 230)
          set(!open)
        }}
      >
        {icon}
        {title}
        <span className="grow" />
        <small>{summary}</small>
        <ChevronDown size={16} />
      </button>
      <div className="foldBody" inert={!open}>
        <div>{children}</div>
      </div>
    </div>
  )
}

function Log({ data }) {
  const [copied, set] = useState(false)
  return (
    <Fold
      title="Activity"
      initial={data.status[1] === 'error'}
      icon={<Activity size={16} />}
      summary={data.activity[0]?.time.slice(11, 19)}
    >
      {data.activity.length ? (
        <>
          <div className="row">
            <button
              className="link"
              onClick={() => {
                send('copy')
                set(true)
                setTimeout(() => set(false), 1600)
              }}
            >
              <Copy size={14} />
              {copied ? 'Copied' : 'Copy details'}
            </button>
            <button className="link" onClick={() => send('clear')}>
              Clear
            </button>
          </div>
          {data.activity.map((e, i) => (
            <details key={e.time + i}>
              <summary>
                <i className={'dot ' + e.level} />
                {e.title}
                <small>{e.time.slice(11, 19)}</small>
              </summary>
              <p>
                {e.detail}{' '}
                <small>
                  {e.code} · {e.source}
                </small>
              </p>
            </details>
          ))}
        </>
      ) : (
        <p>No activity yet.</p>
      )}
    </Fold>
  )
}

function Launch({ data, hint }) {
  if (!data.action && data.status[1] !== 'error') return null
  const task = data.page === 'farming' && data.mode === 'Questing' ? 'questing' : data.page
  return (
    <div className="footer">
      <span className="status">
        <i className={'dot ' + data.status[1]} />
        {data.status[0]}
      </span>
      {data.action && (
        <button className="primary" aria-description={hint} onClick={() => send('run', task)}>
          <Play size={14} fill="currentColor" />
          {data.action}
        </button>
      )}
    </div>
  )
}

export {
  pages,
  fmt,
  date,
  prettyTime,
  pad,
  nav,
  Countdown,
  Dropdown,
  Ring,
  Dial,
  Section,
  Tabs,
  Fold,
  Log,
  Launch,
}
