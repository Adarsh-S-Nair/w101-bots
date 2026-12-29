import React, { useEffect, useState } from 'react'
import { Play, ChevronDown, ChevronRight, Clock3 } from 'lucide-react'
import { agenda, agendaTime } from './agenda'
import { EnergyDial } from './energy'
import { Balances } from './currency'

function Tower({ x, y, size, flag }) {
  return (
    <g transform={'translate(' + x + ' ' + y + ') scale(' + size + ')'}>
      <path fill="#120f1b" d="M-7 0H7V61H-7ZM-10 1Q-4 -8 0 -30Q4 -8 10 1Z" />
      <path fill="#594059" d="M-10 1Q-4 -8 0 -30L-3 -1Z M-7 2H-4V44H-7Z" />
      <path stroke="#c48367" strokeWidth=".8" d="M-10 1H8M-6 -7H6" />
      {flag && <path fill="#f1aa64" d="M0 -27V-43Q5 -39 16 -41L9 -38L14 -36H1V-27Z" />}
      {[-3, 1, 5].map((a) => (
        <path key={a} fill="#ffd58c" d={'M' + a + ' 7l1 -2 1 2v5h-2z'} />
      ))}
      <path fill="#d28c61" d="M-2 22q1 -4 2 0v5h-2z M2 33h2v4H2z" />
    </g>
  )
}

function Skyline() {
  return (
    <svg
      className="skyline"
      aria-hidden="true"
      viewBox="0 0 320 114"
      preserveAspectRatio="xMaxYMax meet"
    >
      <defs>
        <radialGradient id="skyGlow" cx=".6" cy=".84" r=".74">
          <stop stopColor="#df935c" />
          <stop offset=".26" stopColor="#8b5260" />
          <stop offset=".6" stopColor="var(--twilight, #36233e)" />
          <stop offset="1" stopColor="#1a1524" stopOpacity="0" />
        </radialGradient>
        <radialGradient id="moonGlow">
          <stop stopColor="#ffca7d" stopOpacity=".6" />
          <stop offset="1" stopColor="#ffad65" stopOpacity="0" />
        </radialGradient>
      </defs>
      <rect width="320" height="114" fill="url(#skyGlow)" />
      <circle cx="169" cy="46" r="42" fill="url(#moonGlow)" />
      <path fill="#ffe3a2" d="M177 26a20 20 0 1 0 12 29A22 22 0 0 1 177 26Z" />
      <g fill="#ffe5af">
        {Array.from({ length: 54 }, (_, i) => (
          <circle
            key={i}
            cx={59 + ((i * 83) % 259)}
            cy={4 + ((i * i * 11) % 73)}
            r={(i % 3) * 0.22 + 0.34}
            opacity={0.35 + (i % 5) * 0.13}
          />
        ))}
        {[
          [122, 27],
          [91, 52],
          [190, 37],
          [259, 13],
          [298, 39],
          [141, 63],
          [209, 18],
        ].map(([x, y], i) => (
          <path
            key={x}
            className="skyStar"
            style={{ animationDelay: -i * 0.78 + 's' }}
            transform={'translate(' + x + ' ' + y + ') scale(' + (i % 2 ? 0.68 : 1) + ')'}
            d="M0 -5L1 -1 4 0 1 1 0 5 -1 1 -4 0 -1 -1Z"
          />
        ))}
      </g>
      <path
        fill="var(--hills, #532d46)"
        d="M32 110L109 70 127 79 137 78 157 91 202 69 211 75 256 56 275 67 293 53 322 77V114H32Z"
      />
      <path
        fill="#301e35"
        d="M62 114L106 84 116 86 128 83 151 96 174 92 182 85 230 94 284 70 317 92V114Z"
      />
      <Tower x={224} y={49} size={1.04} flag />
      <Tower x={205} y={62} size={0.68} />
      <Tower x={241} y={63} size={0.83} />
      <Tower x={254} y={77} size={0.55} flag />
      <path fill="#17121e" d="M194 86V76H199V71H214L221 62 233 75H252V105H194Z" />
      <path fill="#fbc583" d="M218 78a2 3 0 0 1 4 0v6h-4zM211 80h2v3h-2zM227 80h2v3h-2z" />
      <path
        fill="#100f16"
        d="M60 114L118 102 144 108 177 99 199 84 212 87 223 85 264 91 286 80 320 72V114Z"
      />
      {Array.from({ length: 30 }, (_, i) => {
        const x = i < 16 ? 76 + i * 8 : 260 + 5 * (i - 16)
        return (
          <path
            key={i}
            fill="#100f16"
            transform={
              'translate(' +
              x +
              ' ' +
              (i < 16 ? 111 - Math.max(0, x - 140) * 0.32 : 105 - (x - 260) * 0.2) +
              ') scale(' +
              (0.29 + ((i * 13) % 7) * 0.11 + (x > 280 ? 0.55 : 0)) +
              ')'
            }
            d="M0 -37L5 -22 3 -23 8 -13 5 -14 11 0H2V14H-2V0H-11L-5 -14 -8 -13 -3 -23 -5 -22Z"
          />
        )
      })}
    </svg>
  )
}

export function Wallet({ saved }) {
  return (
    <div className="wallet">
      <Balances saved={saved} />
    </div>
  )
}

export function HomeBanner({
  energy,
  open,
  queue,
  run,
  startGame,
  locked,
  gardenRow,
  reset,
  hatch,
  go,
}) {
  const [expanded, expand] = useState(false)
  // A quiet launcher can go hours without a new snapshot. Refresh local day labels too.
  const [, refresh] = useState(0)
  useEffect(() => {
    const timer = setInterval(() => refresh(Date.now()), 60000)
    return () => clearInterval(timer)
  }, [])
  const events = agenda(energy, gardenRow, reset, hatch)
  const next = events.find((item) => item.at > Date.now() / 1000)
  const { garden, runs, petStep, trivia, stage, message } = queue || {}
  const steps = [
    garden && 'Gardening',
    (runs > 0 || (garden && energy.enabled && energy.pet)) && 'Pet training',
    petStep?.label,
    trivia && 'Trivia',
  ].filter(Boolean)
  const description = steps.join(' → ')
  const idle = !stage && !steps.length
  const showAgenda = !stage && !!next
  const canStart = startGame && !locked && !stage
  const playAll = steps.length > 0 && !stage && !locked && (
    <button
      className="playBots"
      onClick={() => run(description)}
      aria-description={petStep ? description + ' · ' + petStep.name + '. ' + petStep.hint : description}
    >
      <Play size={11} fill="currentColor" aria-hidden="true" />
      Play All
    </button>
  )
  return (
    <>
      <div className="vista">
        <Skyline />
        <EnergyDial e={energy} open={open} />
      </div>
      <div className="playQueue">
        <div className="queueText">
          <div className="queueHeader">
            {playAll ||
              ((!idle || !showAgenda) && (
                <strong>
                  {stage ? 'Play All in progress' : steps.length ? 'Ready to run' : 'Nothing due'}
                </strong>
              ))}
            {showAgenda && (
              <button
                className="nextToggle"
                aria-controls="upcoming"
                aria-label="Up next"
                aria-expanded={expanded}
                onClick={() => expand(!expanded)}
              >
                <span>
                  <Clock3 size={13} />
                  <span className="upNextLabel">Up next</span>
                  <ChevronDown size={14} />
                </span>
                {idle && (
                  <span className="nextSummary">
                    {next.title} · {agendaTime(next.at)}
                  </span>
                )}
              </button>
            )}
          </div>
          {(!idle || !showAgenda) && (
            <div className="routeLine">
              {steps.length
                ? steps.map((step, i) => (
                    <React.Fragment key={step}>
                      {i > 0 && <ChevronRight size={12} aria-hidden="true" />}
                      <span>{step}</span>
                    </React.Fragment>
                  ))
                : 'Check back after the next refill or reset.'}
            </div>
          )}
        </div>
        {canStart && (
          <button
            className="runAll"
            onClick={startGame}
            aria-description="Sign in and stop at character selection"
          >
            <Play size={14} fill="currentColor" aria-hidden="true" />
            Start W101
          </button>
        )}
      </div>
      {showAgenda && (
        <div className="agendaReveal" id="upcoming" inert={!expanded}>
          <div>
            <section className="homeAgenda" aria-label="Upcoming activities">
              {events.map((item, index) => (
                <button
                  key={item.title}
                  data-bot={item.bot}
                  style={{ '--order': index }}
                  onClick={() => go(item.bot)}
                >
                  <time>{agendaTime(item.at)}</time>
                  <span>
                    {item.title}
                    <small>{item.hint}</small>
                  </span>
                  <ChevronRight size={14} />
                </button>
              ))}
            </section>
          </div>
        </div>
      )}
      {message && (
        <div className="queueNotice" role="status">
          {message}
        </div>
      )}
    </>
  )
}
