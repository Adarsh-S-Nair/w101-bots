import React from 'react'
import { PawPrint, Sprout, Zap } from 'lucide-react'
import { Countdown, date, prettyTime, Section, Dropdown, Dial } from './ui'
import { send } from './bridge'

const set = (key, value) => send('energy', { [key]: value })
const stamp = (t) => date(t * 1000, prettyTime)
const rates = ['Member · 7m 30s', 'Standard · 10m']
const gearNames = { regular: 'Regular gear', energy: 'Energy gear' }
const snacks = [40, 45, 50]
const amount = (e) => (e.current === null ? '—' : e.cap ? e.current + ' / ' + e.cap : e.value)
const waiting = {
  checking: 'Checking for Wizard101',
  closed: 'Wizard101 is closed',
  launcher: 'Waiting for the game client',
  multiple: 'Multiple games open',
  background: 'Bring Wizard101 forward',
  hud: 'Show the energy orb',
  confirming: 'Confirming energy',
  error: 'Reader unavailable',
  unknown: 'Game status unknown',
}

function status(e) {
  if (!e.enabled) return 'Paused'
  if (e.current === null) return waiting[e.monitor] || waiting.checking
  if (e.live) return 'Just seen'
  return e.cap ? 'Estimated' : 'Last seen'
}

// Spending targets never describe the capacity of the energy orb.
function gauge(e) {
  const value = e.current === null ? null : e.cap ? e.current : e.value
  const ratio = value === null || !e.cap ? null : Math.min(1, value / e.cap)
  return { value, ratio }
}

function EnergyOrb({ e, mini = false }) {
  const { value, ratio } = gauge(e)
  const title =
    value === null ? status(e) : 'Energy · ' + amount(e) + (!e.cap ? ' · Maximum unknown' : '')
  return (
    <div
      className={'energyOrb' + (mini ? ' smallOrb' : '')}
      title={mini ? undefined : title}
      aria-hidden={mini}
      role={mini ? undefined : 'img'}
      aria-label={mini ? undefined : title}
      data-empty={ratio === null || ratio === 0}
      data-still={!e.enabled}
      style={{ '--surface': (1 - (ratio ?? 0)) * 100 + '%' }}
    >
      <div className="vessel">
        <div className="liquid">
          <svg className="swell" viewBox="0 0 200 16" preserveAspectRatio="none">
            <path d="M0 8 Q25 -4 50 8 T100 8 T150 8 T200 8 V16 H0Z" />
          </svg>
          <svg className="swell front" viewBox="0 0 200 16" preserveAspectRatio="none">
            <path d="M0 8 Q25 0 50 8 T100 8 T150 8 T200 8 V16 H0Z" />
          </svg>
          <i />
          <i />
          <i />
          <i />
        </div>
        {(mini || value === null) && <Zap />}
        {value !== null && <b>{value}</b>}
      </div>
    </div>
  )
}

function EnergyLevel({ e }) {
  const { value, ratio } = gauge(e)
  const full = ratio === 1
  const next = e.anchor + (e.current - e.value + 1) * e.rate
  return (
    <div className="energyLevel">
      <EnergyOrb e={e} />
      <div className="grow">
        <div className="eyebrow">
          {gearNames[e.gear]} · {e.cap ? e.cap + ' max' : 'Maximum unknown'}
        </div>
        <div className="energyHeadline">
          {value === null ? (
            status(e)
          ) : ratio === null ? (
            value + ' energy'
          ) : full ? (
            'Energy full'
          ) : (
            <>
              Next point in <Countdown end={next} />
            </>
          )}
        </div>
        <small className={e.warning ? 'warning' : ''}>
          {e.warning ||
            (value === null
              ? e.enabled
                ? 'Keep the game in front with energy visible.'
                : 'Turn on monitoring to read your energy.'
              : status(e) + ' · ' + (value !== e.value ? e.value + ' at ' : '') + stamp(e.seen))}
        </small>
        {value !== null && !e.warning && (
          <small>
            {full
              ? null
              : !e.cap
                ? 'Set maximum energy to track a full refill.'
                : 'Est. full by ' + stamp(e.fullAt)}
          </small>
        )}
      </div>
    </div>
  )
}

export function EnergyDial({ e, open }) {
  const message = e.warning || status(e)
  const known = e.current !== null && e.cap > 0
  const detail = e.current !== null && !e.cap ? 'Set maximum energy' : message
  const refill = e.fullAt ? 'Estimated full by ' + stamp(e.fullAt) : 'Energy full'
  const description = [message, known && refill].filter(Boolean).join(' · ')
  return (
    <button
      className="energyDial"
      onClick={open}
      aria-label="Energy planner"
      aria-description={amount(e) + ' · ' + description}
      title={description}
    >
      <Dial />
      <EnergyOrb e={e} mini />
      <span className="dialHint">
        <strong>
          {!known ? (
            'Energy'
          ) : e.fullAt ? (
            <>
              Full in <Countdown compact end={e.fullAt} />
            </>
          ) : (
            'Energy full'
          )}
        </strong>
        <small className={e.warning ? 'warning' : ''}>
          {e.warning || (!e.enabled ? 'Monitoring off' : known ? amount(e) + ' energy' : detail)}
        </small>
      </span>
    </button>
  )
}

function NumberField({ label, field, value, min = 0, max = 999 }) {
  return (
    <input
      key={value}
      className="energyField"
      aria-label={label}
      type="text"
      inputMode="numeric"
      maxLength={String(max).length}
      placeholder="Set max"
      defaultValue={value}
      onFocus={(event) => event.target.select()}
      onKeyDown={(event) => {
        if (event.key === 'Escape') event.target.value = value
        if (['Enter', 'Escape'].includes(event.key)) event.target.blur()
      }}
      onBlur={({ target }) => {
        const v = target.value.trim()
        if (field === 'cap' && !v) set(field, 0)
        else if (/^\d+$/.test(v) && +v >= min && +v <= max) set(field, +v)
        target.value = value
      }}
    />
  )
}

function gardenText(e) {
  if (e.due == null) return 'No visit scheduled'
  if (e.current === null) return 'Waiting for a reading'
  if (e.short) return e.short + ' short'
  if (!e.cap && e.value < e.reserve) return 'Enough if max ≥ ' + e.reserve
  return 'Budget covered'
}

export function gardenCost(e) {
  const task =
    e.gardenAction === 'replant' ? 'Replant ' + e.plants : e.careNeeds.join(' + ') || 'Care budget'
  return `${task} · ${e.reserve} energy`
}

export function gardenBalance(e) {
  if (e.garden == null || !e.cap) return gardenText(e)
  const balance = e.short ? e.short + ' short' : e.garden - e.reserve + ' left'
  return `Est. ${e.garden} available · ${balance}`
}

export function trainingAllowance(e) {
  const p = e?.pet
  if (p?.runsNow == null) return null
  const runs = p.runsNow
  const label = (e.live ? '' : 'Est. ') + runs + (runs === 1 ? ' run now' : ' runs now')
  const visit = e.gardenAction === 'replant' ? 'replant' : 'care'
  const balance = e.short
    ? `Already ${e.short} short for ${visit}`
    : `${p.atVisit} at ${visit} · ${e.reserve} needed`
  const spend = `${p.spendNow} energy · ${e.current - p.spendNow} left now`
  return { label, balance, spend, tone: runs ? 'success' : 'warning' }
}

function TrainingBudget({ e }) {
  const allowance = trainingAllowance(e)
  if (!allowance) {
    const reason =
      !e.gardenAction || e.due == null
        ? 'Scan the garden to plan training around your next visit.'
        : e.current === null
          ? 'Waiting for an energy reading.'
          : 'Set your maximum energy to estimate runs.'
    return <small className="trainingBudget">{reason}</small>
  }
  const { label, spend, balance, tone } = allowance
  return (
    <div className="trainingBudget">
      <div>
        <strong className={tone}>
          <Zap size={14} />
          {label}
        </strong>
        <small>{spend}</small>
      </div>
      <div className="energyTime">
        <b>After training</b>
        <small className={e.short ? 'warning' : ''}>{balance}</small>
      </div>
    </div>
  )
}

function trainingTime(e) {
  const p = e.pet
  if (e.current === null) return { primary: e.enabled ? 'Awaiting energy' : 'Monitor off' }
  if (p.split && !p.finish) return { primary: 'Check maximum', note: p.perFeed + ' per snack' }
  const deadline = p.afterGarden || p.finish || p.ready
  if (deadline > Date.now() / 1000) {
    const label = p.split ? 'Est. finish in' : p.afterGarden ? 'After garden' : 'Est.'
    return { deadline, label, when: stamp(deadline), note: stamp(deadline) }
  }
  if (!e.cap && p.cost > e.value) return { primary: 'Check maximum' }
  if (p.safe === false) return { primary: 'Keep garden reserve' }
  return {
    primary: 'Ready to train',
    tone: 'success',
    note: p.safe && e.cap ? 'Garden covered too' : 'Enough energy',
  }
}

function energyNeeded(e) {
  const p = e.pet
  if (p.remaining == null) return p.cost + ' energy needed'
  if (p.afterGarden && p.split) return p.remaining + ' more energy + ' + e.reserve + ' for garden'
  if (p.afterGarden) return p.cost + ' energy · ' + e.reserve + ' reserved'
  if (p.gardenShort) return p.remaining + ' more energy · training only'
  return p.remaining ? p.remaining + ' more energy · ' + p.cost + ' total' : p.cost + ' energy covered'
}

export function Energy({ e, back }) {
  const p = e.pet
  const timing = p && trainingTime(e)
  const next = snacks.indexOf(e.snack)
  const rotation = snacks.map((_, i) => snacks[(next + i) % 3]).join(' → ')
  const visit = e.due && (e.due <= Date.now() / 1000 ? 'Due now' : stamp(e.due))
  return (
    <div className="home enter energy">
      <Section name="Energy" back={back}>
        <span className="secondary">Monitor</span>
        <button
          className="switch"
          role="switch"
          aria-label="Energy monitor"
          aria-checked={e.enabled}
          onClick={() => set('enabled', !e.enabled)}
        >
          <i />
        </button>
      </Section>
      <EnergyLevel e={e} />
      <div className="row energyLine">
        <Sprout size={18} />
        <div className="grow">
          <strong>Couch Potatoes</strong>
          <small>{visit || 'Waiting for a garden scan'}</small>
        </div>
        <div className="energyTime">
          <b>{e.gardenAction ? gardenCost(e) : 'Next garden check'}</b>
          <small className={e.short ? 'warning' : ''}>
            {e.gardenAction ? gardenBalance(e) : 'Scan to estimate energy'}
          </small>
        </div>
      </div>
      <div className="row energyLine">
        <PawPrint size={18} />
        {p ? (
          <>
            <div className="grow">
              <strong>
                Train {p.name} to {p.target}
              </strong>
              <small>
                {p.count} snacks · {p.cost} energy
              </small>
              {p.finish && <small>Train before the orb fills to keep regenerating.</small>}
            </div>
            <div className="energyTime">
              <b className={timing.tone}>
                {timing.deadline ? (
                  <>
                    {timing.label + ' '}
                    <Countdown end={timing.deadline} />
                  </>
                ) : (
                  timing.primary
                )}
              </b>
              <small>{timing.deadline ? energyNeeded(e) : timing.note}</small>
              {timing.deadline && <small>{timing.when}</small>}
            </div>
          </>
        ) : (
          <div className="grow">
            <strong>Pet training</strong>
            <small>No training step in the current Guide</small>
          </div>
        )}
      </div>
      {p && <TrainingBudget e={e} />}
      <div className="eyebrow">Planning settings</div>
      <div className="row">
        <span>Regeneration</span>
        <Dropdown
          label={rates[e.rate === 450 ? 0 : 1]}
          options={rates}
          choose={(i) => set('rate', [450, 600][i])}
        />
      </div>
      <div className="row">
        Maximum energy
        <div className="cluster">
          <Dropdown
            label={gearNames[e.gear]}
            options={Object.values(gearNames)}
            choose={(i) => set('gear', Object.keys(gearNames)[i])}
          />
          <NumberField key={e.gear} label="Maximum energy" field="cap" value={e.maximum || ''} min={1} />
        </div>
      </div>
      <label className="row">
        Care budget <small className="grow">When future needs are unknown</small>
        <NumberField label="Care budget" field="reserve" value={e.careBudget} />
      </label>
      <label className="row">
        Couch Potatoes <small className="grow">{e.perSeed} energy per seed at replant</small>
        <NumberField label="Couch Potato count" field="plants" value={e.plants} min={1} />
      </label>
      {p && (
        <>
          <div className="row">
            <span>Snack XP</span>
            <small className="grow">Skip game · No bonus</small>
            <Dropdown
              label={rotation}
              options={snacks.map((_, i) => snacks.map((_, j) => snacks[(j + i) % 3]).join(' → '))}
              choose={(i) => set('snack', snacks[i])}
            />
          </div>
          <label className="row">
            Current pet XP{' '}
            <small className="grow">
              {p.xp === p.scanned
                ? 'From scan · Edit for this session'
                : 'Session estimate · Scanned ' + p.scanned}
            </small>
            <NumberField label="Current pet XP" field="xp" value={p.xp} max={p.total - 1} />
            <span>/ {p.total}</span>
          </label>
        </>
      )}
    </div>
  )
}
