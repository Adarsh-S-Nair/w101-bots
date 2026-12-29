import React from 'react'
import { ChevronDown, PawPrint, Sprout, Zap } from 'lucide-react'
import { Countdown, date, prettyTime, Section, Dropdown } from './ui'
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

export function EnergyOrb({ e, mini = false }) {
  const { value, ratio } = gauge(e)
  const title =
    value === null ? status(e) : 'Energy · ' + amount(e) + (!e.cap ? ' · Maximum unknown' : '')
  return (
    <div
      className={'energyOrb' + (mini ? ' smallOrb' : '')}
      data-tip={mini ? undefined : title}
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
        {!mini && value !== null && <b>{value}</b>}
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
  const known = e.current != null && e.cap > 0
  const refill = known && (e.fullAt ? 'Full by ' + stamp(e.fullAt) : 'Energy full')
  const description = [amount(e), e.warning || status(e), refill].filter(Boolean).join(' · ')
  return (
    <button
      className="energyDial"
      onClick={open}
      aria-label="Energy planner"
      aria-description={description}
    >
      <span className="orbFrame">
        <svg viewBox="0 0 100 100" aria-hidden="true" fill="currentColor">
          <g fill="none" stroke="currentColor">
            <circle cx="50" cy="50" r="43" opacity=".48" />
            <circle cx="50" cy="50" r="46" opacity=".6" strokeDasharray="1 5.02" strokeWidth="2" />
          </g>
          {[0, 90, 180, 270].map((angle) => (
            <path key={angle} transform={'rotate(' + angle + ' 50 50)'} d="M50 0L52.6 6 50 11 47.4 6Z" />
          ))}
        </svg>
        <EnergyOrb e={e} mini />
      </span>
      <span className="dialHint">
        <span className="energyLabel">{known && !e.live ? 'Est. energy' : 'Energy'}</span>
        <strong>
          {e.current == null ? '—' : known ? e.current : e.value}
          {known && <span> / {e.cap}</span>}
        </strong>
        {known && (
          <span className="energyTrack">
            <span style={{ width: Math.min(100, (100 * e.current) / e.cap) + '%' }} />
          </span>
        )}
        <small>
          {e.warning ? (
            'Check settings'
          ) : !e.enabled ? (
            'Tracking off'
          ) : e.current == null ? (
            'No reading'
          ) : !known ? (
            'Set maximum'
          ) : e.fullAt ? (
            <>
              Full in <Countdown compact end={e.fullAt} />
            </>
          ) : (
            'Energy full'
          )}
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
  if (e.youngCheck) return `Care at Mature · ${e.reserve} energy`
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
  const count = runs + (runs === 1 ? ' run' : ' runs')
  const label = (e.live ? '' : 'Est. ') + count + ' now'
  const compact = (e.live ? '' : '~') + count
  const visit = e.youngCheck ? 'Mature' : e.gardenAction === 'replant' ? 'replant' : 'care'
  const short = p.short ?? e.short
  const balance = short
    ? `${short} short for ${visit}`
    : `${p.atVisit} at ${visit} · ${e.reserve} needed`
  const available = p.available ?? e.current
  const equipped = p.cap ? `${available}/${p.cap} energy with ${p.name}` : ''
  const spend = `${p.spendNow} energy · ${available - p.spendNow} left now`
  return { label, compact, balance, spend, equipped, short, tone: runs ? 'success' : 'warning' }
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
  const { label, spend, balance, tone, equipped, short } = allowance
  return (
    <div className="trainingBudget">
      <div>
        <strong className={tone}>
          <Zap size={14} />
          {label}
        </strong>
        {equipped && <small>{equipped}</small>}
        <small>{spend}</small>
      </div>
      <div className="energyTime">
        <b>After training</b>
        <small className={short ? 'warning' : ''}>{balance}</small>
      </div>
    </div>
  )
}

function Sandglass() {
  return (
    <svg className="sandglass" aria-hidden="true" viewBox="0 0 72 76">
      <defs>
        <linearGradient id="brass">
          <stop stopColor="#ae6927" />
          <stop offset=".28" stopColor="#fff7af" />
          <stop offset=".66" stopColor="#e8a843" />
          <stop offset="1" stopColor="#966021" />
        </linearGradient>
        <linearGradient id="glass">
          <stop stopColor="#36648e" />
          <stop offset=".45" stopColor="#382561" />
          <stop offset="1" stopColor="#7f65ac" />
        </linearGradient>
      </defs>
      <g fill="url(#brass)" stroke="#623618" strokeWidth="1.4">
        <rect x="13" y="9" width="5" height="57" rx="2" />
        <rect x="54" y="9" width="5" height="57" rx="2" />
        <path
          fill="url(#glass)"
          stroke="#eece99"
          d="M21 12C21 32 33 32 33 38S21 44 21 64H51C51 44 39 44 39 38S51 32 51 12Z"
        />
        <rect x="10" y="6" width="52" height="7" rx="3" />
        <rect x="10" y="63" width="52" height="7" rx="3" />
      </g>
      <path
        fill="#ffd36c"
        d="M25 23Q26 27 36 36Q46 27 47 23Q37 25 25 23M23 61Q28 61 36 54Q44 61 49 61Z"
      />
      <path
        className="fallingSand"
        d="M36 36V54"
        stroke="#fff2a4"
        strokeWidth="2"
        strokeDasharray="2 3"
      />
      <path stroke="#fff" strokeWidth="2" strokeLinecap="round" fill="none" d="M25 16l1 4M26 53l2 -4" />
      <path fill="#ffdf78" d="M8 23l2 6 5 2-5 2-2 6-2-6-5-2 5-2ZM63 37l2 7 6 2-6 2-2 7-2-7-6-2 6-2Z" />
    </svg>
  )
}

export function TrainingEstimate({ e, warning, ready }) {
  const p = e?.pet
  const eta = p?.milestones?.[p.nextStage]
  if (!eta || !e.enabled || warning)
    return (
      <p>
        {warning ||
          (!e?.enabled
            ? 'Energy monitoring is off.'
            : 'Waiting for updated energy and garden readings.')}
      </p>
    )
  const now = Date.now() / 1000
  const later = eta.at > now
  return (
    <>
      <details className="trainingEstimate">
        <summary>
          <Sandglass />
          <div className="grow">
            <b>
              {later ? 'Est. time to ' : 'Energy to reach '}
              {eta.stage}
            </b>
            <strong>{later ? <Countdown compact end={eta.at} /> : 'Ready now'}</strong>
            {later && <small>{stamp(eta.at)}</small>}
          </div>
          <ChevronDown size={15} />
        </summary>
        <div className="estimateDetails">
          <div>
            {eta.first > now
              ? 'Next run around ' + stamp(eta.first)
              : 'Energy available for the first run now.'}
          </div>
          <div>
            {eta.visits
              ? `${eta.garden} energy for ${eta.visits} garden ${eta.visits === 1 ? 'visit' : 'visits'}${eta.replants ? ' including replanting' : ''}.`
              : 'You can finish before the next paid garden visit and cover its reserve.'}
          </div>
          <div>
            {p.nextSnack
              ? `Expected next · ${p.nextSnack.name} (~${p.nextSnack.xp} XP). Based on the last verified snack counts.`
              : eta.average
                ? `${eta.average} XP per run over the last ${eta.sampleSize} verified ${eta.sampleSize === 1 ? 'feed' : 'feeds'}.`
                : 'Using the snack rotation in Energy settings.'}{' '}
            Assumes one energy every {e.rate === 450 ? '7m 30s' : '10m'} and training as energy becomes
            available. You start each batch.
          </div>
        </div>
      </details>
      <div className="trainingCosts">
        <div>
          <b>{(p.total - p.xp).toLocaleString()}</b>XP left
        </div>
        <div>
          <b>~{eta.runs}</b>
          {eta.runs === 1 ? 'run' : 'runs'}
        </div>
        <div>
          <b>{eta.energy}</b>energy
        </div>
      </div>
      {!ready && (
        <div className="nextFeed">
          {eta.first > now ? (
            <>
              Next run in <Countdown compact end={eta.first} />
            </>
          ) : (
            'Check energy and garden reserve'
          )}
        </div>
      )}
    </>
  )
}

function trainingTime(e) {
  const p = e.pet
  if (!e.enabled || e.current === null) return { primary: e.enabled ? 'Awaiting energy' : 'Monitor off' }
  const eta = p.milestones?.[p.target]
  if (eta) {
    if (eta.at <= Date.now() / 1000)
      return { primary: 'Ready to train', tone: 'success', note: 'Garden covered too' }
    return { deadline: eta.at, label: 'Est. in', when: stamp(eta.at) }
  }
  if (p.milestones) return { primary: 'Awaiting garden update' }
  if (p.split && !p.finish) return { primary: 'Check maximum', note: p.maxFeed + ' per snack' }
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
  const eta = p.milestones?.[p.target]
  if (eta) return eta.garden ? `${eta.energy} training + ${eta.garden} garden` : 'Garden reserve covered'
  if (p.remaining == null) return p.cost + ' energy needed'
  if (p.afterGarden && p.split) return p.remaining + ' more energy + ' + e.reserve + ' for garden'
  if (p.afterGarden) return p.cost + ' energy · ' + e.reserve + ' reserved'
  if (p.gardenShort) return p.remaining + ' more energy · training only'
  return p.remaining ? p.remaining + ' more energy · ' + p.cost + ' total' : p.cost + ' energy covered'
}

export function Energy({ e, back }) {
  const p = e.pet
  const estimate = p?.milestones?.[p.target]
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
                {estimate?.runs ?? p.count} snacks · {estimate?.energy ?? p.cost} energy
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
            <small className="grow">
              {p.nextSnack
                ? 'Forecast uses snack counts'
                : estimate?.average
                  ? 'Forecast uses recent XP'
                  : 'Skip game · No bonus'}
            </small>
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
