import React, { useEffect, useState } from 'react'
import { Play, ChevronDown, ChevronRight, Clock3, Trash2 } from 'lucide-react'
import { agenda, agendaTime } from './agenda'
import { Wizard } from './wizard'
import { EnergyDial } from './energy'
import { Balances } from './currency'
import gameEmblem from './start-w101.webp'

export function Wallet({ saved }) {
  return (
    <div className="wallet">
      <Balances saved={saved} />
    </div>
  )
}

export function StartGame({ onClick, disabled }) {
  return (
    <button
      className="startGame"
      onClick={onClick}
      disabled={disabled}
      aria-label="Start W101"
      aria-description="Sign in and stop at character selection"
    >
      <img src={gameEmblem} alt="" draggable={false} />
    </button>
  )
}

export function HomeBanner({
  energy,
  profiles,
  review,
  mobile,
  choose,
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
  return (
    <>
      <div className="vista">
        {profiles ? (
          <Wizard
            key={profiles.active}
            profiles={profiles}
            mobile={mobile}
            choose={choose}
            energy={energy}
            open={open}
          />
        ) : (
          <EnergyDial e={energy} open={open} />
        )}
        {!mobile && review && profiles ? (
          <div className="wizardActions">
            {canStart && <StartGame onClick={startGame} />}
            <button
              className="deleteWizard"
              onClick={() => review(profiles.active)}
              title="Go to character selection and review this wizard before deleting"
            >
              <Trash2 size={14} aria-hidden="true" />
              Delete wizard
            </button>
          </div>
        ) : (
          canStart && <StartGame onClick={startGame} />
        )}
      </div>
      <div className="playQueue">
        <div className="queueText">
          <div className="queueHeader">
            {(!idle || !showAgenda) && (
              <strong>
                {stage ? 'Play All in progress' : steps.length ? 'Ready to run' : 'Nothing due'}
              </strong>
            )}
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
                  Up next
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
        {steps.length > 0 && !stage && !locked && (
          <button
            className="homeLaunch runAll"
            onClick={() => run(description)}
            aria-description={
              petStep ? description + ' · ' + petStep.name + '. ' + petStep.hint : description
            }
          >
            <Play size={14} fill="currentColor" aria-hidden="true" />
            Play All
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
