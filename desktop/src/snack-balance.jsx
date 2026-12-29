import React, { useEffect, useRef } from 'react'
import { ChevronDown, Citrus, IceCreamBowl, PawPrint, Wheat } from 'lucide-react'
import './snack-balance.css'

function stamp(at) {
  return new Date(at * 1000).toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

function SnackBasket() {
  return (
    <svg width="24" height="24" viewBox="0 0 32 32" aria-hidden="true">
      <g stroke="#482312" strokeWidth="1.5" strokeLinejoin="round">
        <path d="M6 18C2 11 6 5 11 7c4-3 9 3 4 11" fill="#f96749" />
        <path d="M11 7Q9 1 3 3q2 5 8 4Z" fill="#98d667" />
        <path d="M12 17 21 5c6-6 12 0 8 6l-9 11" fill="#ffc75d" />
        <path d="m21 6 3 3m-6 1 3 3" stroke="#b7672a" />
        <path d="M4 15h24l-3 13H7Z" fill="#b65e26" />
        <path d="M11 17l1 10m9-10-1 10M6 22h20" stroke="#ffbe5c" />
        <rect x="2" y="13" width="28" height="5" rx="2" fill="#ffcf78" />
      </g>
    </svg>
  )
}

const foods = [
  ['Fancy Yogurt', IceCreamBowl, '#e783a7'],
  ['Captain Canteloupe', Citrus, '#75c485'],
  ['Golden Wheat Bread', Wheat, '#dfa34e'],
]

export function SnackInventory({ stock, mobile = false }) {
  const ref = useRef()
  useEffect(() => {
    if (mobile) return
    const close = (event) => {
      const panel = ref.current
      if (panel?.open && !panel.contains(event.target)) panel.open = false
    }
    document.addEventListener('pointerdown', close)
    document.addEventListener('focusin', close)
    return () => {
      document.removeEventListener('pointerdown', close)
      document.removeEventListener('focusin', close)
    }
  }, [mobile])
  const total = stock?.total?.toLocaleString() ?? '—'
  return (
    <details
      ref={ref}
      className={'snackInventory' + (mobile ? '' : ' snackPopover')}
      onKeyDown={(e) => {
        if (!mobile && e.key === 'Escape' && ref.current.open) {
          e.stopPropagation()
          ref.current.open = false
        }
      }}
    >
      <summary aria-label={`Mega snacks · ${stock?.stale ? 'Last known ' : ''}${total}`}>
        <SnackBasket />
        {mobile && 'Mega snacks'}
        <b>{stock?.stale && 'Last seen '}{total}</b>
        {!mobile && <ChevronDown size={14} />}
      </summary>
      <div className="snackDetails">
        {!mobile && <strong>Mega snacks</strong>}
        {stock ? (
          <>
            {foods.map(([name, Icon, color]) => (
              <div className="snackItem" key={name}>
                <Icon size={17} color={color} />
                {name}
                <b>{stock.counts[name]}</b>
              </div>
            ))}
            <small>
              {stock.source === 'harvest' ? 'Elder harvest' : 'Pet training'} · {stamp(stock.at)}
            </small>
            {stock.stale && <small className="warning">Waiting for a fresh count</small>}
          </>
        ) : (
          <small>Counts appear after the first verified snack check.</small>
        )}
      </div>
    </details>
  )
}

export function SnackSummary({ balance: b }) {
  if (b.spent == null) return b.days ? 'Tracking feeds' : 'Awaiting training'
  if (b.produced == null) return b.spent.toFixed(1) + ' used/day'
  const net = (Math.round(b.produced * 10) - Math.round(b.spent * 10)) / 10
  return (
    <span style={{ color: net < 0 ? 'var(--amber)' : 'var(--green)' }}>
      {b.days < b.cycle ? 'Early est.' : 'Est.'}{' '}
      {net ? Math.abs(net) + (net < 0 ? ' short/day' : ' extra/day') : 'breaking even'}
    </span>
  )
}

function Rate({ icon, label, value, max }) {
  return (
    <div className="snackRate">
      <span>
        {icon}
        {label}
      </span>
      <div aria-hidden="true">
        <i style={{ width: (100 * value) / max + '%' }} />
      </div>
      <b>{value == null ? '—' : value.toFixed(1) + '/day'}</b>
    </div>
  )
}

export function SnackBalance({ balance: b }) {
  const max = Math.max(1, b.spent, b.produced)
  const period = b.days < 2 ? (b.days * 24).toFixed(1) + ' hours' : Number(b.days.toFixed(1)) + ' days'
  return (
    <div className="snackBalance">
      <Rate icon={<Wheat />} label="Est. harvest" value={b.produced} max={max} />
      <Rate icon={<PawPrint />} label="Training" value={b.spent} max={max} />
      {b.spent != null && b.cycle && (
        <div className="snackCycle">
          At this pace, training uses about <b>{Math.round(b.spent * b.cycle)} snacks</b> per crop.
        </div>
      )}
      <p>
        {b.produced == null
          ? 'Scan a healthy plot to estimate production.'
          : b.harvests >= 2
            ? `${b.harvests} Elder passes averaged ${b.cycle.toFixed(1)} days apart. Harvest attempts may overstate drops.`
            : `A full harvest should yield ${b.plants} snacks every ${b.cycle.toFixed(1)} days.`}{' '}
        {b.spent == null
          ? 'Training pace appears after a day of feed history.'
          : `Training averaged over ${period} (${b.used} verified ${b.used === 1 ? 'feed' : 'feeds'})${b.days < b.cycle ? ', less than one crop' : ''}.`}
      </p>
      {b.stock != null && (
        <div className="snackStock">
          <span>Last count · {stamp(b.stockAt)}</span>
          <b>{b.stock} snacks</b>
          {b.change != null && (
            <span>
              {b.change > 0 ? '+' : ''}
              {b.change} since {stamp(b.changeSince)}
            </span>
          )}
        </div>
      )}
    </div>
  )
}
