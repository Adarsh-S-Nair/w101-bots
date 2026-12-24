import React, { useState } from 'react'
import { ChevronLeft, ChevronRight, LogOut, BookOpen, Crown, Clock } from 'lucide-react'
import { Emblem } from './emblems'
import {
  pages,
  pageLabel,
  fmt,
  date,
  prettyTime,
  Countdown,
  Dropdown,
  Ring,
  Dial,
  Section,
  Log,
  Launch,
} from './ui'
import { send } from './bridge'
import { Energy, EnergyDial } from './energy'
import { Garden } from './garden'
import { MoonTrail, OverviewRow } from './overview'
import { CurrencyIcon } from './currency'
import { ActivityLink, Timeline } from './timeline'

function ExitBar({ saved, session }) {
  const ready = session === 'client'
  const hint = ready
    ? 'Equip Ctrl+3, save energy, gold and Crowns, then close Wizard101'
    : 'Enter the world in one Wizard101 window to save and exit'
  const timestamp = saved
    ? 'Saved ' +
      date(saved.seen * 1000, {
        month: 'short',
        day: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
      })
    : 'Use Save & Exit to record your balances'
  return (
    <div className="exitBar">
      <div className="balances digits grow" role="group" aria-label={timestamp}>
        <div
          aria-description={
            saved ? `${timestamp} · Gold cap ${saved.gold_max.toLocaleString()}` : timestamp
          }
        >
          <CurrencyIcon currency="gold" />
          <div>
            <small>Gold</small>
            <strong>{saved?.gold.toLocaleString() ?? '—'}</strong>
          </div>
        </div>
        <div aria-description={timestamp}>
          <CurrencyIcon currency="crowns" />
          <div>
            <small>Crowns</small>
            <strong>{saved?.crowns.toLocaleString() ?? '—'}</strong>
          </div>
        </div>
      </div>
      <button disabled={!ready} aria-description={hint} onClick={() => send('saveExit')}>
        Save &amp; Exit <LogOut size={16} aria-hidden="true" />
      </button>
    </div>
  )
}

function Home({ home }) {
  const [energy, showEnergy] = useState(false)
  const [activity, showActivity] = useState(false)
  if (activity) return <Timeline home={home} back={() => showActivity(false)} />
  if (energy) return <Energy e={home.energy} back={() => showEnergy(false)} />
  return (
    <div className="home">
      <div className="hero">
        <MoonTrail />
        <EnergyDial e={home.energy} open={() => showEnergy(true)} />
        <div className="eyebrow">
          {date(Date.now(), { weekday: 'long', month: 'long', day: 'numeric' })}
        </div>
        <h1>Overview</h1>
      </div>
      <div className="overview">
        {pages
          .filter((name) => home[name])
          .map((name, i) => (
            <OverviewRow key={name} name={name} index={i} row={home[name]} energy={home.energy} />
          ))}
      </div>
      <ActivityLink latest={home.timeline?.[0]} open={() => showActivity(true)} />
      <ExitBar saved={home.lastExit} session={home.Farming.session} />
    </div>
  )
}

function RunHistory({ t }) {
  const [week, set] = useState(0)
  const end = new Date()
  end.setHours(0, 0, 0, 0)
  end.setDate(end.getDate() - 7 * week)
  const days = Array.from({ length: 7 }, (_, i) => {
    const day = new Date(end)
    day.setDate(day.getDate() - 6 + i)
    const runs = t.runs.filter((r) => new Date(r.started).toDateString() === day.toDateString())
    return { day, runs, count: runs.reduce((n, r) => n + r.quizzes, 0) }
  })
  const max = Math.max(10, ...days.map((d) => d.count))
  const runs = days.flatMap((d) => d.runs).sort((a, b) => b.started.localeCompare(a.started))
  const count = days.reduce((n, d) => n + d.count, 0)
  return (
    <section className="quizHistory" aria-label="Trivia history">
      <div className="row">
        <h3 className="grow">History</h3>
        <button
          className="icon"
          disabled={!t.runs.some((r) => new Date(r.started) < days[0].day)}
          aria-label="Earlier week"
          onClick={() => set(week + 1)}
        >
          <ChevronLeft />
        </button>
        <b>
          {date(days[0].day, { month: 'short', day: 'numeric' })} –{' '}
          {date(end, { month: 'short', day: 'numeric', year: 'numeric' })}
        </b>
        <button className="icon" disabled={!week} aria-label="Later week" onClick={() => set(week - 1)}>
          <ChevronRight />
        </button>
      </div>
      <div className="bars" key={week}>
        {days.map(({ day, count, runs }) => (
          <div
            key={day.toString()}
            aria-description={`${date(day, { month: 'short', day: 'numeric' })} · ${count} quizzes · ${fmt(runs.reduce((n, r) => n + r.seconds, 0))}`}
          >
            <b>{count}</b>
            <i style={{ height: Math.max(3, (count / max) * 42) }} />
            <small>{date(day, { weekday: 'short' })}</small>
          </div>
        ))}
      </div>
      <div className="weekTotals digits">
        <span>
          <BookOpen />
          {count} quizzes
        </span>
        <span aria-description="Estimated at 10 Crowns per recorded quiz. Your account balance may differ.">
          <Crown />
          {count * 10} estimated Crowns
        </span>
        <span>
          <Clock />
          {fmt(runs.reduce((n, r) => n + r.seconds, 0))} total
        </span>
      </div>
      {t.warning && <p>{t.warning}</p>}
      {!runs.length && <p>No runs this week.</p>}
      {runs.map((r, i) => (
        <details key={r.started + i}>
          <summary>
            {date(r.started, prettyTime)}
            <small>
              {r.quizzes} quizzes · {fmt(r.seconds)}
            </small>
            <b
              className={
                r.outcome === 'Failed' ? 'error' : r.outcome === 'Completed' ? 'success' : 'secondary'
              }
            >
              {r.outcome}
            </b>
            <ChevronRight size={14} aria-hidden="true" />
          </summary>
          <p>
            {r.detail} {r.previous > 0 && r.previous + ' earlier quizzes.'}
          </p>
        </details>
      ))}
    </section>
  )
}

function Trivia({ data }) {
  const t = data.trivia
  return (
    <>
      <Section name="Trivia" />
      <div className="scroll trivia">
        <div className="feature quizProgress">
          <Ring fraction={t.done / t.total} steps={t.total} tone="accent">
            <strong className="quizCount">
              {t.done} / {t.total}
              <small>quizzes</small>
            </strong>
          </Ring>
          <div>
            <div className="eyebrow">{t.reset ? 'Estimated reset' : 'Total run time'}</div>
            <h2>{t.reset ? <Countdown end={t.reset} /> : fmt(t.elapsed)}</h2>
            <p>
              {t.reset
                ? 'Run time · ' + fmt(t.elapsed)
                : t.last
                  ? 'Last reward run · ' + fmt(t.last)
                  : 'No previous reward run'}
            </p>
          </div>
          <p className="quizNote">{data.description}</p>
        </div>
        <Log data={data} />
        <RunHistory t={t} />
      </div>
      <Launch data={data} />
    </>
  )
}

function Farm({ data }) {
  return (
    <>
      <Section name={pageLabel('Farming')} />
      <div className="scroll">
        <div className="farm">
          <Dial small />
          <Emblem name="Farming" />
        </div>
        <div className="row">
          <h3>Run mode</h3>
          <Dropdown
            custom
            label={data.mode}
            options={data.modes}
            choose={(i) => send('mode', data.modes[i])}
          />
        </div>
        <p>{data.hint}</p>
        <Log data={data} />
      </div>
      <Launch data={data} />
    </>
  )
}

export { Home, Trivia, Garden, Farm }
