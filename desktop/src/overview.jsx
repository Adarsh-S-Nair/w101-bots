import React from 'react'
import { ChevronRight, Zap } from 'lucide-react'
import { gardenBalance, gardenCost, trainingAllowance } from './energy'
import { Countdown, Spark, nav } from './ui'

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

function Emblem({ name }) {
  return (
    <svg
      className="emblem"
      viewBox="0 0 32 32"
      aria-hidden="true"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {name === 'Trivia' && (
        <>
          <path d="M16 14Q11 10 4 10v15q7 0 12 3 5-3 12-3V10q-7 0-12 4v14" />
          <Spark x={16} y={6} size={0.76} />
        </>
      )}
      {name === 'Gardening' && (
        <>
          <g className="sprout">
            <path d="M16 26v-7q0-6 4-9M16 22l-4-4" />
            <path d="M17 14Q15 5 27 4q0 11-10 10ZM14 20Q5 22 4 12q10-1 10 8Z" />
          </g>
          <path d="M8 27q8-2 16 0" />
          <Spark x={9} y={6} size={0.53} delay={-1.4} />
        </>
      )}
      {name === 'Farming' && (
        <>
          <path d="m5 24 14-14 3 3L8 27Z M15 14l3 3" />
          <Spark x={24} y={7} size={0.87} delay={-2.5} />
          <Spark x={12} y={7} size={0.46} />
          <Spark x={25} y={19} size={0.52} delay={-1.7} />
        </>
      )}
      {name === 'Pets' && (
        <>
          <path d="M16 14c-3 0-4 3-7 6-4 5-1 9 4 7q3-1 6 0c5 2 8-2 4-7-3-3-4-6-7-6Z" />
          <g fill="currentColor" stroke="none">
            <ellipse cx="11.5" cy="8" rx="2.4" ry="3.5" transform="rotate(-12 11.5 8)" />
            <ellipse cx="20.5" cy="8" rx="2.4" ry="3.5" transform="rotate(12 20.5 8)" />
            <ellipse cx="5.5" cy="14" rx="2" ry="3" transform="rotate(-26 5.5 14)" />
            <ellipse cx="26.5" cy="14" rx="2" ry="3" transform="rotate(26 26.5 14)" />
          </g>
          <Spark x={16} y={21} size={0.61} delay={-3.6} />
        </>
      )}
    </svg>
  )
}

function QuizGems({ row }) {
  const done = Math.round(row.fraction * row.segments)
  return (
    <div className="quizGems" aria-hidden="true">
      {Array.from({ length: row.segments }, (_, i) => (
        <i key={i} style={{ '--gem': i }} className={i < done ? 'earned' : ''} />
      ))}
    </div>
  )
}

function Growth({ fraction }) {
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
    <div className="growth" aria-hidden="true">
      {vine}
      <div style={{ clipPath: `inset(0 ${100 - fraction * 100}% 0 0)` }}>{vine}</div>
    </div>
  )
}

function Schedule({ name, row, energy }) {
  const quiz = name === 'Trivia'
  const e = !quiz && energy.gardenAction && energy
  const energyHint = e && [gardenCost(e), gardenBalance(e)].join(' · ')
  return (
    <div className="readout" title={[row.when, row.note, energyHint].filter(Boolean).join(' · ')}>
      {quiz ? <QuizGems row={row} /> : <Growth fraction={row.fraction} />}
      <small className={row.tone}>
        {row.deadline ? (
          <>
            {quiz ? 'Reset' : 'Check'} in <Countdown compact end={row.deadline} />
          </>
        ) : e ? (
          row.primary
        ) : (
          [row.caption, row.primary].filter(Boolean).join(' · ')
        )}
        {e && (
          <span className={e.short ? 'warning' : ''} aria-label={energyHint}>
            {' · '}
            <Zap size={12} aria-hidden="true" />
            {e.reserve}
          </span>
        )}
      </small>
    </div>
  )
}

const actions = {
  train: 'Rescan for XP',
  pair: 'Hatch pets',
  kiosk: 'Kiosk hatch',
  complete: 'Goal complete',
  verify: 'Check talents',
  fresh: 'Find a base',
}

function PetProgress({ row, pet }) {
  if (!pet)
    return (
      <div className="readout">
        <b>{actions[row.route] || 'View collection'}</b>
        <small>{row.count} in collection</small>
      </div>
    )
  const percent = (100 * pet.xp) / pet.total
  return (
    <div className="readout" title={`${pet.total - pet.xp} XP to ${pet.nextStage}`}>
      <div
        className="xpTrack"
        role="progressbar"
        aria-label={`XP to ${pet.nextStage}`}
        aria-valuenow={pet.xp}
        aria-valuemin={0}
        aria-valuemax={pet.total}
      >
        <div style={{ width: percent + '%' }} />
      </div>
      <small className="digits">
        {pet.xp.toLocaleString()} / {pet.total.toLocaleString()} XP · {Math.floor(percent)}%
      </small>
    </div>
  )
}

export function OverviewRow({ name, row, energy, index }) {
  const pet = energy.pet
  const allowance = name === 'Pets' && trainingAllowance(energy)
  let subtitle = [row.value, row.status].filter(Boolean).join(' · ')
  if (name === 'Farming') subtitle = row.value
  if (name === 'Pets' && pet) subtitle = `Train ${pet.name} to ${pet.nextStage}`
  return (
    <button
      className="summary enter"
      data-session={row.session}
      style={{ '--i': index }}
      onClick={() => nav(name)}
    >
      <Emblem name={name} />
      <div className="grow">
        <strong>{name}</strong>
        {allowance && (
          <span
            className={'runsNow ' + allowance.tone}
            title={allowance.spend + ' · ' + allowance.balance}
          >
            <Zap size={12} />
            {allowance.label}
          </span>
        )}
        <small title={subtitle}>{subtitle}</small>
      </div>
      {name === 'Pets' ? (
        <PetProgress row={row} pet={pet} />
      ) : name === 'Farming' ? (
        <div className="readout">
          <b className="sessionLight">{row.status}</b>
          <small>{row.note}</small>
        </div>
      ) : (
        <Schedule name={name} row={row} energy={energy} />
      )}
      <ChevronRight className="chev" size={15} />
    </button>
  )
}
