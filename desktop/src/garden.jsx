import React from 'react'
import {
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  Clock3,
  Leaf,
  ScrollText,
  Settings2,
  TimerReset,
  Wheat,
  Zap,
} from 'lucide-react'
import { send } from './bridge'
import { date, prettyTime, Fold, Launch, Log, Section } from './ui'
import { gardenBalance, gardenCost } from './energy'
import { elderEstimated, GardenArt } from './garden-art'
import { SnackBalance, SnackSummary } from './snack-balance'
import './garden.css'

function GardenHeader({ g }) {
  return (
    <Section name="Gardening">
      {g.count > 1 && (
        <div className="scanPicker" aria-label="Garden scans" role="group">
          <button
            className="icon"
            aria-label="Older scan"
            disabled={g.index === g.count - 1}
            onClick={() => send('reading', g.index + 1)}
          >
            <ChevronLeft />
          </button>
          <small aria-description={date(g.reading.observed_at * 1000, prettyTime)}>
            {g.index ? `Scan ${g.index + 1} of ${g.count}` : 'Latest scan'}
          </small>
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
      <button className="icon gardenTool" aria-label="Mock log" onClick={() => send('mockLog')}>
        <ScrollText />
      </button>
      <button className="icon gardenTool" aria-label="Debug tools" onClick={() => send('debug')}>
        <Settings2 />
      </button>
    </Section>
  )
}

function Plant({ g }) {
  const Status = g.tone === 'success' ? CircleCheck : CircleAlert
  const estimated = !g.index && elderEstimated(g.reading?.stage, g.percent / 100)
  const stage = estimated ? 'Elder (est.)' : g.stage
  const progress = g.percent == null ? undefined : Math.floor(g.percent) + '% to Elder'
  const description = ['Couch Potatoes', stage, progress].filter(Boolean).join(' · ')
  return (
    <div className="gardenPortrait">
      <div role="img" aria-label={description} aria-description={progress}>
        <GardenArt
          stage={estimated ? 'Elder' : g.reading?.stage}
          percent={g.percent}
          needsCare={g.tone === 'warning' || ['Wilting', 'Dead'].includes(g.reading?.condition)}
        />
      </div>
      <div className="grow">
        <div className="plantName">
          <h3>Couch Potatoes</h3>
          {stage && <span className={g.reading.condition ? 'warning' : ''}>{stage}</span>}
        </div>
        {g.reading ? (
          <>
            {g.elder ? (
              <div className="elderTime">
                <h2 className="digits">{g.elder}</h2>
                <small>until Elder (est.)</small>
              </div>
            ) : estimated ? (
              <p>Last scan · {g.stage}</p>
            ) : g.index ? (
              <p>{date(g.reading.observed_at * 1000, prettyTime)}</p>
            ) : (
              g.note && <p>{g.note}</p>
            )}
            {g.elder && g.note !== 'estimated' && <small className="warning">{g.note}</small>}
            <div className={'plantHealth ' + g.tone}>
              <Status size={15} />
              {g.health}
            </div>
          </>
        ) : (
          <p>Launch Gardening to read your plants and estimate the next check.</p>
        )}
      </div>
    </div>
  )
}

function Visit({ g }) {
  const e = g.energy
  if (!g.next && !e) return null
  return (
    <div className="gardenVisit">
      {g.next && (
        <div>
          <div className="gardenLabel">
            <Clock3 size={15} />
            Next check
          </div>
          <b>{g.next}</b>
          {g.until && <small>{g.until.replace(/^·\s*/, '')}</small>}
        </div>
      )}
      {e && (
        <div aria-description={e.due ? date(e.due * 1000, prettyTime) : undefined}>
          <div className="gardenLabel">
            <Zap size={15} />
            Energy reserve
          </div>
          <b>{gardenCost(e)}</b>
          <small className={e.short ? 'warning' : ''}>{gardenBalance(e)}</small>
        </div>
      )}
    </div>
  )
}

function Switch({ label, checked, action }) {
  return (
    <button
      className="switch"
      role="switch"
      aria-label={label}
      aria-checked={checked}
      onClick={() => send(action, !checked)}
    >
      <i />
    </button>
  )
}

function Schedule({ g }) {
  return (
    <div className="gardenSchedule">
      <Fold title="Auto-run" icon={<TimerReset size={17} />} summary={g.autoNote}>
        {g.auto && (
          <div className="row setting">
            <div>
              <b>Quit after auto-run</b>
              <small>Save &amp; Exit runs only after a successful visit that opened Wizard101.</small>
            </div>
            <Switch label="Quit after auto-run" checked={g.quitAfterAuto} action="gardenQuit" />
          </div>
        )}
        <p>Keep the launcher open. Scheduled checks wait for one minute of inactivity.</p>
      </Fold>
      <Switch label="Auto-run" checked={g.auto} action="auto" />
    </div>
  )
}

export function Garden({ data }) {
  const g = data.garden
  return (
    <>
      <GardenHeader g={g} />
      <div className="scroll gardenPage">
        {g.missed && (
          <p className="warning alert">
            <CircleAlert size={18} />
            Missed visit {g.missedAt && date(g.missedAt * 1000, prettyTime)}. Launch Gardening to update.
          </p>
        )}
        {g.warning && <p className="warning">{g.warning}</p>}
        <div className="enter" key={g.index}>
          <Plant g={g} />
          <Visit g={g} />
          {g.reading && (
            <Fold title="Growth details" icon={<Leaf size={16} />} summary={g.stageTime || g.effect}>
              <div className="row gardenLikes">
                <b>Likes &amp; dislikes</b>
                <small>{g.effect}</small>
              </div>
              {[...g.likes, ...g.missing].map(([label, n, s], i) => (
                <div key={i} className={'row stat ' + (n == null ? 'subhead' : '')}>
                  <span>{label}</span>
                  <span className={n == null ? '' : n < 0 ? 'success' : 'warning'}>{s}</span>
                </div>
              ))}
            </Fold>
          )}
        </div>
        {g.snacks && !g.index && (
          <Fold
            title="Mega snack balance"
            icon={<Wheat size={16} />}
            summary={<SnackSummary balance={g.snacks} />}
          >
            <SnackBalance balance={g.snacks} />
          </Fold>
        )}
        <Schedule g={g} />
        <Log data={data} />
      </div>
      <Launch data={data} hint={data.hint} />
    </>
  )
}
