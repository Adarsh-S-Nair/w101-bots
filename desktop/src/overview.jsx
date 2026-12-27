import React from 'react'
import { Emblem } from './emblems'
import { ChevronRight, Check, Clock3, Play, TriangleAlert, Zap } from 'lucide-react'
import { send } from './bridge'
import { HatchClock, useHatchWait } from './hatch'
import { elderEstimated, GardenArt } from './garden-art'
import { gardenBalance, gardenCost, trainingAllowance } from './energy'
import { Countdown, Spark, date, nav, pageLabel, prettyTime } from './ui'

// A small arc of stars in the space between the date and the energy dial.
export function MoonTrail() {
  return (
    <svg className="moonTrail" viewBox="0 0 200 74" fill="currentColor" aria-hidden="true">
      <g fill="none" stroke="currentColor" strokeWidth=".8">
        <path d="M3 48Q84 -18 196 45" opacity=".24" />
        <path d="M26 52Q95 1 179 49" opacity=".42" strokeDasharray="1 5" strokeLinecap="round" />
      </g>
      <path
        d="M104 8a14 14 0 1 0 13 19A13 13 0 0 1 104 8Z"
        fill="var(--base)"
        stroke="currentColor"
        strokeWidth="1.2"
      />
      <Spark x={110} y={16} size={0.8} />
      <Spark x={41} y={25} size={0.92} delay={-2.3} />
      <Spark x={150} y={24} size={0.8} delay={-3.6} />
      <Spark x={80} y={46} size={0.62} delay={-1.3} />
      <Spark x={126} y={52} size={0.45} delay={-4.2} />
      <path
        d="m60 36 20 10 24-4 22 10 21-9"
        fill="none"
        stroke="currentColor"
        strokeWidth=".7"
        opacity=".3"
      />
      {[
        [60, 36],
        [104, 42],
        [147, 43],
        [18, 37],
        [65, 18],
        [77, 9],
        [133, 13],
        [175, 34],
        [48, 51],
        [94, 60],
      ].map(([x, y]) => (
        <circle key={x} cx={x} cy={y} r="1.1" opacity=".68" />
      ))}
    </svg>
  )
}

export function TriviaStreak({ streak, compact = false }) {
  if (!streak || (!streak.days && compact)) return null
  const { days, today } = streak
  const label = days ? days + '-day streak' : 'Start a streak'
  const hint = today
    ? 'All ten quizzes complete today.'
    : 'Complete all ten quizzes today to ' + (days ? 'keep it going.' : 'start your streak.')
  return (
    <span
      className={'triviaStreak' + (today ? ' earnedToday' : '')}
      role="img"
      aria-label={label + '. ' + hint}
      aria-description={hint + ' Based on reward runs on this PC.'}
    >
      <svg viewBox="0 0 30 36" aria-hidden="true">
        <g className="flame">
          <path
            d="M14 3C16 14 4 13 6 22Q3 20 3 16C-3 34 18 40 26 29Q32 21 23 12Q24 17 21 18Q23 8 14 3Z"
            fill="#fb5521"
            stroke="#9d361c"
            strokeWidth="1.2"
          />
          <path d="M16 10C16 17 6 19 9 26L5 23C5 36 26 36 25 21L20 25Q22 17 16 10Z" fill="#ffaf22" />
          <path d="M15 19Q15 23 11 26C7 33 21 36 21 27L18 29Q20 25 15 19Z" fill="#fff3a3" />
        </g>
        <path className="ember" d="M6 7L7 10L10 11L7 12L6 15L5 12L2 11L5 10Z" fill="#ffcb55" />
        <circle className="ember" cx="24" cy="7" r="1.8" fill="#ff922b" />
      </svg>
      {compact ? days + (days === 1 ? ' day' : ' days') : label}
    </span>
  )
}

export function QuizGems({ row }) {
  const done = Math.round(row.fraction * row.segments)
  return (
    <div className="quizGems" aria-hidden="true">
      {Array.from({ length: row.segments }, (_, i) => (
        <i key={i} style={{ '--gem': i }} className={i < done ? 'earned' : ''} />
      ))}
    </div>
  )
}

export function Growth({ fraction, stage }) {
  const progress = Math.max(0, Math.min(1, fraction || 0)) * 100 + '%'
  const vine = (
    <svg viewBox="0 0 172 22" fill="currentColor" aria-hidden="true">
      <path
        d="M1 12Q16 8 33 11T65 11T97 11T129 11T161 11"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.7"
      />
      {Array.from({ length: 10 }, (_, i) => (
        <g
          key={i}
          transform={`translate(${3 + i * 16} ${[11, 10, 11, 12][i % 4]}) scale(1 ${i % 2 ? -1 : 1})`}
        >
          <path d="M0 0Q2-9 14-9Q10 1 0 0Z" />
          <path d="M0 0Q2-9 14-9Q7-6 0 0Z" className="leafLight" />
        </g>
      ))}
      <path d="M156 11q8-7 16 0-8 7-16 0Z" />
      <path className="leafLight" d="M156 11q8-7 16 0Z" />
    </svg>
  )
  return (
    <div className="growth" aria-hidden="true" style={{ '--progress': progress }}>
      {vine}
      <div>{vine}</div>
      <GardenArt compact stage={elderEstimated(stage, fraction) ? 'Elder' : stage} />
    </div>
  )
}

export function GardenBudget({ energy: e }) {
  // A healthy seedling's first check is free. Its reserve is for a later visit.
  if (!e.gardenAction || e.youngCheck != null || !e.reserve || e.due == null) return null
  const known = e.enabled && !e.warning && e.garden != null && e.cap > 0
  const label = known
    ? `${e.garden} energy expected, ${e.reserve} needed · ${e.short ? e.short + ' short' : 'Enough energy'}`
    : `${e.reserve} energy needed · Forecast unavailable`
  return (
    <span className="gardenBudget" role="img" aria-label={label} aria-description={label}>
      <Zap size={12} aria-hidden="true" />
      {e.reserve}
      {known &&
        (e.short ? (
          <TriangleAlert size={13} color="var(--amber)" aria-hidden="true" />
        ) : (
          <Check size={14} color="var(--green)" aria-hidden="true" />
        ))}
    </span>
  )
}

function Schedule({ name, row, energy }) {
  const quiz = name === 'Trivia'
  const e = !quiz && energy.gardenAction && energy
  const energyHint = e && [gardenCost(e), gardenBalance(e)].join(' · ')
  const label =
    !quiz && row.action
      ? row.caption || row.primary
      : [row.caption, row.primary].filter(Boolean).join(' · ')
  return (
    <div
      className="readout"
      aria-description={[row.when, row.note, !quiz && row.status, energyHint]
        .filter(Boolean)
        .join(' · ')}
    >
      {quiz ? <QuizGems row={row} /> : <Growth stage={row.stage} fraction={row.fraction} />}
      <small className={row.tone}>
        <span className="visitLabel">
          {row.deadline ? (
            <>
              {quiz ? 'Reset' : 'Check'} in <Countdown compact end={row.deadline} />
            </>
          ) : (
            label
          )}
        </span>
        {e && <GardenBudget energy={e} />}
      </small>
    </div>
  )
}

const actions = {
  train: 'Rescan for XP',
  pair: 'Hatch pets',
  kiosk: 'Kiosk hatch',
  egg: 'Check saved egg',
  complete: 'Goal complete',
  verify: 'Check talents',
  fresh: 'Find a base',
}

export function PetMarker({ portrait, percent }) {
  return portrait ? (
    <img className="petMarker" src={portrait} alt="" style={{ '--progress': percent + '%' }} />
  ) : null
}

function PetProgress({ row, pet }) {
  if (row.step)
    return (
      <div className="readout" aria-description={row.step.hint}>
        <b>{row.step.label}</b>
        <small>{row.step.name}</small>
      </div>
    )
  if (!pet)
    return (
      <div className="readout">
        <b>{row.action || actions[row.route] || 'View collection'}</b>
        <small>{row.count} in collection</small>
      </div>
    )
  const percent = (100 * pet.xp) / pet.total
  const projected = Math.min(pet.total, pet.xp + (pet.gainNow || 0))
  const estimate = (100 * projected) / pet.total
  const preview = projected > pet.xp
  const hint = preview
    ? `Est. +${pet.gainNow.toLocaleString()} XP in ${pet.runsNow} ${pet.runsNow === 1 ? 'run' : 'runs'} · ${projected === pet.total ? 'Reaches ' + pet.nextStage : projected.toLocaleString() + ' / ' + pet.total.toLocaleString() + ' XP'}`
    : `${pet.total - pet.xp} XP to ${pet.nextStage}`
  return (
    <div className="readout xpReadout" aria-description={hint}>
      <div
        className="xpTrack"
        role="progressbar"
        aria-label={`${pet.name} XP to ${pet.nextStage}`}
        aria-valuenow={pet.xp}
        aria-valuetext={`${pet.xp} of ${pet.total} XP. ${hint}`}
        aria-valuemin={0}
        aria-valuemax={pet.total}
      >
        {preview && <span className="xpEstimate" style={{ width: estimate + '%' }} />}
        <div style={{ width: percent + '%' }} />
        <PetMarker portrait={row.portrait} percent={percent} />
      </div>
      <small className="digits">
        {pet.xp.toLocaleString()} / {pet.total.toLocaleString()} XP · {Math.floor(percent)}%
        {preview && <b className="xpTarget"> → {Math.floor(estimate)}%</b>}
      </small>
    </div>
  )
}

function TrainingReminder({ energy }) {
  const pet = energy.pet
  const { by, fullAt, excess, soon } = pet.reminder
  const cap = pet.cap ?? energy.cap
  const when = (time) => date(time * 1000, prettyTime)
  const limit = pet.cap ? `${cap} energy with ${pet.name}` : `${cap} energy`
  const hint = excess
    ? `Switching to ${pet.name} would drop energy from ${energy.current} to ${cap}. Use ${excess} energy elsewhere first to avoid losing it.`
    : fullAt
      ? `${by ? 'Train by ' + when(by) : 'Train now'} · Est. ${limit} at ${when(fullAt)}`
      : `Already at ${limit}. Train now to make room for refills.`
  return (
    <span className={'trainHint ' + (soon ? 'warning' : 'muted')} aria-description={hint}>
      <Clock3 size={12} aria-hidden="true" />
      {excess ? (
        `Swap loses ${excess}`
      ) : by ? (
        <span>
          Train within <Countdown compact end={by} />
        </span>
      ) : (
        'Train now'
      )}
    </span>
  )
}

export function OverviewRow({ name, row, energy, index }) {
  const cooling = useHatchWait(row.hatchTimer)
  const pet = energy.pet
  const allowance = name === 'Pets' && trainingAllowance(energy)
  let actionLabel = row.action
  if (name === 'Gardening') actionLabel = 'Check garden now'
  if (name === 'Trivia' && row.action === 'Resume') actionLabel = 'Resume Trivia'
  if (name === 'Pets' && pet) actionLabel = `Choose training runs for ${pet.name}`
  if (row.step) actionLabel = `${row.step.label} · ${row.step.name}. ${row.step.hint}`
  const value =
    name === 'Gardening' && elderEstimated(row.stage, row.fraction) ? 'Elder (est.)' : row.value
  let subtitle = [value, row.status].filter(Boolean).join(' · ')
  let subtitleHint
  if (name === 'Farming' || (name === 'Gardening' && row.action)) subtitle = value
  if (cooling && row.step) subtitle = `${row.step.label} · ${row.step.name}`
  if (name === 'Pets' && pet) {
    const eta = pet.milestones?.[pet.nextStage]
    subtitle = `Train ${pet.name} · ${pet.age} → ${pet.nextStage}`
    subtitleHint = `${pet.name} is ${pet.age}. Check the next talent at ${pet.nextStage}.`
    if (eta && eta.at > Date.now() / 1000) {
      const time = date(eta.at * 1000, { weekday: 'short', hour: 'numeric', minute: '2-digit' })
      subtitleHint += ` Estimated ${time}.`
    }
  }
  return (
    <div className="overviewRow enter" style={{ '--i': index }}>
      <button className="summary" data-session={row.session} onClick={() => nav(name)}>
        <Emblem name={name} />
        <div className="grow">
          <strong>{pageLabel(name)}</strong>
          {name === 'Trivia' && <TriviaStreak streak={row.streak} compact />}
          {allowance && (
            <span
              className={'runsNow ' + allowance.tone}
              aria-description={[
                pet.reminder && allowance.label,
                allowance.equipped,
                allowance.spend,
                allowance.balance,
              ]
                .filter(Boolean)
                .join(' · ')}
            >
              <Zap size={12} />
              {pet.reminder ? allowance.compact : allowance.label}
            </span>
          )}
          {allowance && pet.reminder && <TrainingReminder energy={energy} />}
          <small aria-description={subtitleHint ?? subtitle}>{subtitle}</small>
        </div>
        {name === 'Pets' ? (
          cooling && !pet?.total ? (
            <HatchClock compact timer={row.hatchTimer} />
          ) : (
            <PetProgress row={row} pet={pet} />
          )
        ) : name === 'Farming' ? (
          <div className="readout">
            <b className="sessionLight">{row.status}</b>
          </div>
        ) : (
          <Schedule name={name} row={row} energy={energy} />
        )}
        {!row.action && <ChevronRight className="chev" size={15} />}
      </button>
      {row.action && (
        <button
          className="primary quickRun"
          aria-label={actionLabel}
          data-tip={actionLabel}
          onClick={() => (row.step ? send('quickPet', row.step.id) : send('quickRun', name))}
        >
          <Play size={14} fill="currentColor" aria-hidden="true" />
        </button>
      )}
    </div>
  )
}
