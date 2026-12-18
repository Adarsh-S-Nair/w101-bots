import React, { useState, useEffect } from 'react'
import {
  ChevronLeft,
  ChevronRight,
  WandSparkles,
  Settings2,
  CircleAlert,
  Coins,
  Crown,
  LogOut,
  Zap,
} from 'lucide-react'
import {
  pages,
  fmt,
  date,
  prettyTime,
  Countdown,
  Dropdown,
  Ring,
  Dial,
  Section,
  Tabs,
  Fold,
  Log,
  Launch,
} from './ui'
import { send } from './bridge'
import { Energy, EnergyDial, gardenBalance, gardenCost } from './energy'
import { MoonTrail, OverviewRow } from './overview'

function ExitBar({ saved, session }) {
  const ready = session === 'client'
  const hint = ready
    ? 'Equip Ctrl+3, save energy, gold and Crowns, then close Wizard101'
    : 'Enter the world in one Wizard101 window to save and exit'
  return (
    <div className="exitBar">
      <div className="grow">
        {saved ? (
          <>
            <small>
              Saved{' '}
              {date(saved.seen * 1000, {
                month: 'short',
                day: 'numeric',
                hour: 'numeric',
                minute: '2-digit',
              })}
            </small>
            <div className="balances digits">
              <span title="Energy at save">
                <Zap size={14} className="accent" />
                {saved.energy}/{saved.cap}
              </span>
              <span title={`Gold · Maximum ${saved.gold_max.toLocaleString()}`}>
                <Coins size={14} className="warning" />
                {saved.gold.toLocaleString()} gold
              </span>
              <span>
                <Crown size={14} className="success" />
                {saved.crowns.toLocaleString()} Crowns
              </span>
            </div>
          </>
        ) : (
          <>
            <strong>Character balances</strong>
            <small>Save energy, gold and Crowns before quitting.</small>
          </>
        )}
      </div>
      <button disabled={!ready} title={hint} onClick={() => send('saveExit')}>
        <LogOut size={15} /> Save &amp; exit
      </button>
    </div>
  )
}

function Home({ home }) {
  const [energy, showEnergy] = useState(false)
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
    <div className="enter">
      <div className="row">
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
        {days.map(({ day, count }) => (
          <div key={day.toString()}>
            <b>{count}</b>
            <i style={{ height: Math.max(3, (count / max) * 56) }} />
            <small>{date(day, { weekday: 'short' })}</small>
          </div>
        ))}
      </div>
      <h3 title="10 crowns per recorded quiz. Account balance unverified.">
        {count} quizzes · {count * 10} estimated crowns · {fmt(runs.reduce((n, r) => n + r.seconds, 0))}{' '}
        total
      </h3>
      {t.warning && <p>{t.warning}</p>}
      {!runs.length && <p>No runs this week.</p>}
      {runs.map((r, i) => (
        <details key={r.started + i}>
          <summary>
            {date(r.started, prettyTime)}
            <small>
              {r.quizzes} quizzes · {fmt(r.seconds)}
            </small>
            <b className={r.outcome === 'Failed' ? 'error' : 'secondary'}>{r.outcome}</b>
          </summary>
          <p>
            {r.detail} {r.previous > 0 && r.previous + ' earlier quizzes.'}
          </p>
        </details>
      ))}
    </div>
  )
}

function Trivia({ data }) {
  const [history, set] = useState(false)
  useEffect(() => {
    const back = (e) => {
      if (e.key === 'Escape') set(false)
    }
    window.addEventListener('keydown', back)
    return () => window.removeEventListener('keydown', back)
  }, [])
  const t = data.trivia
  return (
    <>
      <Section name="Trivia" />
      <Tabs
        items={['Progress', 'History']}
        value={history ? 'History' : 'Progress'}
        change={(key) => set(key === 'History')}
      />
      <div className="scroll" key={String(history)}>
        {history ? (
          <RunHistory t={t} />
        ) : (
          <div className="enter">
            <div className="feature">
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
            </div>
            <p>{data.description}</p>
            <Log data={data} />
          </div>
        )}
      </div>
      <Launch data={data} />
    </>
  )
}

function Garden({ data }) {
  const g = data.garden
  return (
    <>
      <Section name="Gardening">
        <button className="link" onClick={() => send('mockLog')}>
          Mock log
        </button>
        <button className="link" onClick={() => send('debug')}>
          <Settings2 size={16} />
          Debug tools
        </button>
      </Section>
      <div className="scroll">
        {g.missed && (
          <p className="warning alert">
            <CircleAlert size={18} />
            Missed visit {g.missedAt && date(g.missedAt * 1000, prettyTime)}. Launch Gardening to update.
          </p>
        )}
        {g.warning && <p className="warning">{g.warning}</p>}
        <div className="row">
          <h3>Couch Potatoes</h3>
          {g.count > 1 && (
            <div className="cluster">
              <button
                className="icon"
                aria-label="Older scan"
                disabled={g.index === g.count - 1}
                onClick={() => send('reading', g.index + 1)}
              >
                <ChevronLeft />
              </button>
              <small>{g.index ? 'Earlier scan ' + (g.index + 1) : 'Latest scan'}</small>
              <button
                className="icon"
                aria-label="Newer scan"
                disabled={!g.index}
                onClick={() => send('reading', g.index - 1)}
              >
                <ChevronRight />
              </button>
            </div>
          )}
        </div>
        {g.reading ? (
          <div className="enter" key={g.index}>
            <div className="feature plant">
              <Ring fraction={(g.percent || 0) / 100} tone="success">
                <strong>
                  {g.percent == null ? '—' : Math.floor(g.percent) + '%'}
                  <small>to Elder</small>
                </strong>
              </Ring>
              <div>
                <div className="eyebrow">{g.stage}</div>
                <h2>{g.elder || g.stageTime || g.note || g.health}</h2>
                <small>
                  {g.elder ? 'Until Elder · ' + g.note : ''} {g.elder && g.stageTime}
                </small>
                {(g.elder || g.stageTime || g.note) && <p className={g.tone}>{g.health}</p>}
              </div>
            </div>
            {g.next && (
              <div className="row">
                <span>Next check</span>
                <b>
                  {g.next} {g.until}
                </b>
              </div>
            )}
            {g.energy && (
              <div className="row">
                <span>Energy needed</span>
                <div className="energyTime">
                  <b>{gardenCost(g.energy)}</b>
                  <small className={g.energy.short ? 'warning' : ''}>{gardenBalance(g.energy)}</small>
                </div>
              </div>
            )}
            <Fold title="Likes & dislikes" summary={g.effect}>
              {[...g.likes, ...g.missing].map(([label, n, s], i) => (
                <div key={i} className={'row stat ' + (n == null ? 'subhead' : '')}>
                  <span>{label}</span>
                  <span className={n == null ? '' : n < 0 ? 'success' : 'warning'}>{s}</span>
                </div>
              ))}
            </Fold>
          </div>
        ) : (
          <p className="empty">Launch Gardening to read your plants.</p>
        )}
        <div className="row setting">
          <div>
            <b>Auto-run</b>
            <small>{g.autoNote}</small>
          </div>
          <button
            className="switch"
            role="switch"
            aria-label="Auto-run"
            aria-checked={g.auto}
            onClick={() => send('auto', !g.auto)}
          >
            <i />
          </button>
        </div>
        <Log data={data} />
        <small>{data.hint}</small>
      </div>
      <Launch data={data} />
    </>
  )
}

function Farm({ data }) {
  return (
    <>
      <Section name="Farming" />
      <div className="scroll">
        <div className="farm">
          <Dial small />
          <WandSparkles size={45} />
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
