import React, { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, BookOpen, Crown, Clock, Navigation, Radar } from 'lucide-react'
import { Emblem, ExitDoor } from './emblems'
import { nav, fmt, date, prettyTime, Countdown, Ring, Dial, Section, Log, Launch } from './ui'
import { send } from './bridge'
import { Energy } from './energy'
import { Garden } from './garden'
import { OverviewRow, TriviaStreak } from './overview'
import { NewWizard } from './create-wizard'
import trashCan from './delete-wizard.webp'
import { Portrait } from './wizard'
import { HomeBanner, Wallet } from './home'
import { ActivityLink, Timeline } from './timeline'

function DeleteWizardDialog({ wizard, token }) {
  const dialog = useRef(null)
  const [phrase, setPhrase] = useState('')
  const ready = phrase.toUpperCase() === 'ABRACADABRA'
  useEffect(() => {
    const node = dialog.current
    node.showModal()
    const timer = setTimeout(() => send('cancelWizardDeletion'), 60000)
    return () => {
      clearTimeout(timer)
      node.close()
    }
  }, [])
  function confirm() {
    if (!ready || !dialog.current.open) return
    dialog.current.close()
    send('confirmWizardDeletion', { id: wizard.id, token, phrase })
  }
  return (
    <dialog
      ref={dialog}
      className="deleteDialog"
      aria-labelledby="deleteTitle"
      aria-describedby="deleteWarning"
      onCancel={() => send('cancelWizardDeletion')}
    >
      <header>
        <Portrait wizard={wizard} />
        <div>
          <h2 id="deleteTitle">Delete {wizard.name}?</h2>
          <strong>
            Level {wizard.level} &middot; {wizard.school}
          </strong>
        </div>
      </header>
      <p id="deleteWarning">
        You will permanently lose this wizard's progress and items. The launcher will verify the wizard
        at character selection and delete them without asking again.
      </p>
      <label>
        Type <strong>ABRACADABRA</strong> to confirm
        <input
          autoComplete="off"
          spellCheck={false}
          value={phrase}
          onChange={(event) => setPhrase(event.target.value)}
        />
      </label>
      <div className="exitBar">
        <button onClick={() => send('cancelWizardDeletion')}>Cancel</button>
        <button className="primary deleteWizard" disabled={!ready} onClick={confirm}>
          <img src={trashCan} alt="" draggable={false} />
          Delete permanently
        </button>
      </div>
    </dialog>
  )
}

function HomeActions({ home, data }) {
  const wizard = home.profiles?.wizards.find(
    (item) => item.id === home.profiles.active && item.id === data.deletableWizard,
  )
  if (!wizard && !home.canExit && !home.exitBlock) return null
  const hint =
    'Verify the wizard, equip Ctrl+3, check backpack space, save energy, the refill timer, gold and Crowns, then close Wizard101.'
  return (
    <div className="exitBar">
      {wizard && (
        <button
          className="primary deleteWizard"
          aria-haspopup="dialog"
          onClick={() => send('beginWizardDeletion', wizard.id)}
        >
          <img src={trashCan} alt="" draggable={false} />
          Delete wizard
        </button>
      )}
      {(home.canExit || home.exitBlock) && (
        <button
          className="primary saveExit"
          disabled={!home.canExit}
          aria-description={home.exitBlock || hint}
          onClick={() => send('saveExit')}
        >
          <ExitDoor />
          Save &amp; Exit
        </button>
      )}
      {wizard && data.deletionToken && (
        <DeleteWizardDialog key={data.deletionToken} wizard={wizard} token={data.deletionToken} />
      )}
    </div>
  )
}

function Home({ home, data }) {
  const createDialog = useRef(null)
  const canCreate = !home.inWorld && ['closed', 'launcher', 'client'].includes(home.Questing?.session)
  const [energy, showEnergy] = useState(false)
  const [activity, showActivity] = useState(false)
  if (activity) return <Timeline home={home} back={() => showActivity(false)} />
  if (energy) return <Energy e={home.energy} back={() => showEnergy(false)} />
  return (
    <div className="home">
      <div className="hero enter">
        <h1>Overview</h1>
        <Wallet saved={home.lastExit} />
      </div>
      <HomeBanner
        profiles={home.profiles}
        create={canCreate ? () => createDialog.current.showModal() : undefined}
        locked={!!data.wizardBlock}
        choose={(id) => send('wizard', id)}
        energy={home.energy}
        gardenRow={home.Gardening}
        reset={home.Trivia?.deadline}
        hatch={home.Pets?.hatchTimer}
        go={nav}
        open={() => showEnergy(true)}
        queue={home.playAll}
        startGame={
          !home.canExit &&
          ['closed', 'launcher'].includes(home.Questing?.session) &&
          (() => send('startGame'))
        }
        run={() => send('playAll', home.playAll?.petStep?.id)}
      />
      {canCreate && <NewWizard dialog={createDialog} />}
      <div className="overview">
        {['Gardening', 'Pets', 'Trivia', 'Questing']
          .filter((name) => home[name])
          .map((name, i) => (
            <OverviewRow key={name} name={name} index={i} row={home[name]} energy={home.energy} />
          ))}
      </div>
      <div className="homeFooter">
        <ActivityLink latest={home.timeline?.[0]} open={() => showActivity(true)} />
        <HomeActions home={home} data={data} />
      </div>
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
          <div className="quizNote">
            <TriviaStreak streak={t.streak} />
            <p>{data.description}</p>
          </div>
        </div>
        <Log data={data} />
        <RunHistory t={t} />
      </div>
      <Launch data={data} />
    </>
  )
}

function Questing({ data }) {
  return (
    <>
      <Section name="Questing" />
      <div className="scroll questStep">
        <div className="questArt" aria-hidden="true">
          <Dial small />
          <Emblem name="Questing" />
        </div>
        <strong>Quest Helper</strong>
        <h2 aria-live="polite">
          {data.objective || 'Show the Quest Helper in game to see your next objective.'}
        </h2>
      </div>
      <div className="questNavigate">
        <button
          className="primary patrolToggle"
          aria-pressed={!!data.patrolOverlay}
          title="See estimated pull ranges while you move the wizard yourself"
          onClick={() => send('patrolOverlay', !data.patrolOverlay)}
        >
          <Radar size={18} /> {data.patrolOverlay ? 'Hide Patrol Overlay' : 'Patrol Overlay'}
        </button>
        <button
          className="primary"
          disabled={!!data.navigationBlock || !data.wizardId}
          onClick={() => send('navigate', data.wizardId)}
        >
          <Navigation size={17} /> Navigate to Quest Destination
        </button>
        {data.patrolOverlay && (
          <div className="patrolScale" role="group" aria-label="Preview pull radius">
            <strong>Preview radius</strong>
            {[50, 60, 75, 90, 100].map((percent) => (
              <button
                key={percent}
                aria-pressed={data.patrolRadius === percent}
                onClick={() => send('patrolRadius', percent)}
              >
                {percent}%
              </button>
            ))}
          </div>
        )}
        <small aria-live="polite">
          {data.navigationBlock ||
            (data.patrolOverlay
              ? data.patrolIssue || 'View only. Return to the game to test the overlay.'
              : 'ML navigation stops at the tracked Talk To NPC. Start Questing also talks and continues.')}
        </small>
      </div>
      <Launch data={data} hint={data.hint} />
    </>
  )
}

export { Home, Trivia, Garden, Questing }
