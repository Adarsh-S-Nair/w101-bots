import React from 'react'
import { PawPrint, Wheat } from 'lucide-react'
import './snack-balance.css'

function stamp(at) {
  return new Date(at * 1000).toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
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
          <span>Last tray · {stamp(b.stockAt)}</span>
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
