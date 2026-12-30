import React, { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, LogOut, BookOpen, Crown, Clock, Navigation } from 'lucide-react'
import { Emblem } from './emblems'
import { nav, fmt, date, prettyTime, Countdown, Ring, Dial, Section, Log, Launch } from './ui'
import { backend, send } from './bridge'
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
  if (!wizard && !home.canExit) return null
  const hint =
    'Equip Ctrl+3, check backpack space, save energy, the refill timer, gold and Crowns, then close Wizard101'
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
      {home.canExit && (
        <button aria-description={hint} onClick={() => send('saveExit')}>
          Save &amp; Exit <LogOut size={16} aria-hidden="true" />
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
  const canCreate = !home.canExit && ['closed', 'launcher', 'client'].includes(home.Questing?.session)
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
        startGame={['closed', 'launcher'].includes(home.Questing?.session) && (() => send('startGame'))}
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

function Bestiary({ names }) {
  const [filter, setFilter] = useState('')
  const [selected, setSelected] = useState('')
  const [entry, setEntry] = useState(null)
  const matches = names.filter((name) => name.toLowerCase().includes(filter.trim().toLowerCase()))
  const name = matches.includes(selected) ? selected : matches[0]
  useEffect(() => {
    let live = true
    if (name)
      backend.creature(name, (value) => {
        if (live) setEntry(JSON.parse(value))
      })
    return () => {
      live = false
    }
  }, [name])
  return (
    <details className="bestiary">
      <summary>Enemy guide · {names.length} creatures</summary>
      <input
        aria-label="Search enemies"
        placeholder="Search enemies"
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
      />
      {matches.length ? (
        <select aria-label="Enemy" value={name} onChange={(e) => setSelected(e.target.value)}>
          {matches.map((n) => (
            <option key={n}>{n}</option>
          ))}
        </select>
      ) : (
        <p>No matching creature</p>
      )}
      {entry && entry.name === name && (
        <>
          <p>
            <strong>{entry.name}</strong> ·{' '}
            {[
              entry.school,
              entry.kind,
              entry.rank && 'Rank ' + entry.rank,
              entry.health && entry.health.toLocaleString() + ' HP',
            ]
              .filter(Boolean)
              .join(' · ')}
            <br />
            {[entry.world, ...entry.locations].filter(Boolean).join(' · ')}
          </p>
          {entry.minions.length > 0 && <p>Minions · {entry.minions.join(', ')}</p>}
          {entry.damage_per_pip && (
            <p>
              Natural hit · {entry.damage_per_pip} {entry.natural_school} per pip
            </p>
          )}
          {entry.details.length ? (
            <table>
              <thead>
                <tr>
                  <th>Listed spells</th>
                  <th>Hit or type</th>
                  <th>Pips</th>
                  <th>Accuracy</th>
                </tr>
              </thead>
              <tbody>
                {entry.details.map((s) => (
                  <tr key={s.name}>
                    <td>{s.name}</td>
                    <td>{s.range?.join('-') || s.types?.join(' / ') || '—'}</td>
                    <td>{s.pips ?? '—'}</td>
                    <td>{s.accuracy ? s.accuracy + '%' : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p>No spells listed</p>
          )}
          {entry.coverage && <p>{entry.coverage}</p>}
          <small>
            Wizard101 Wiki on Fandom · CC BY-SA · Revision {entry.revision} ·{' '}
            {entry.updated.slice(0, 10)}. Entries may be incomplete or outdated. Questing checks the
            location, deck and simulated risk before approaching a solo enemy.
          </small>
        </>
      )}
    </details>
  )
}

function BattleReport({ battle }) {
  const opponent = battle.opponent ?? 'Previous fight'
  const partial = Boolean(battle.unresolved?.length)
  const enemyHP = battle.enemyHP
  const percent = (n) => (100 * n).toFixed(1) + '%'
  const win = (n) => (n === 1 ? 'All trials' : percent(n))
  const date = new Date(battle.seen * 1000)
  return (
    <div className="battleReport">
      <div className="battleHeading">
        <strong>
          {opponent}
          {enemyHP && ' · ' + enemyHP + ' HP'}
        </strong>
        <span>{partial ? 'Partial estimate' : battle.safe ? 'Ready at last check' : 'High risk'}</span>
      </div>
      <small>
        {battle.zone && battle.zone + ' · '}
        Last check {date.toLocaleString()} · {battle.hp} HP · {battle.mana} mana
      </small>
      {partial && <p>Questing paused. The simulation excludes {battle.unresolved.join(', ')}.</p>}
      <div className="battleOdds">
        <div>
          You first<b>{win(battle.first)}</b>
        </div>
        <div>
          Enemy first<b>{win(battle.second)}</b>
        </div>
        <div>
          Opening KO<b>{percent(battle.after)}</b>
        </div>
      </div>
      <small>
        Estimated wins over {battle.trials.toLocaleString()} trials per order ·{' '}
        {battle.rounds.toFixed(2)} rounds on average
      </small>
      <details>
        <summary>
          Starter Deck · {battle.size} active · {Math.min(7, battle.size)} drawn
        </summary>
        {battle.after > battle.before && (
          <p>
            Turning off {battle.disabled?.join(', ')} raised the opening KO estimate from{' '}
            {percent(battle.before)} to {percent(battle.after)}.
          </p>
        )}
        <table>
          <thead>
            <tr>
              <th>Spell</th>
              <th>Pips</th>
              <th>Effect</th>
              <th>Miss</th>
              <th>Draw</th>
            </tr>
          </thead>
          <tbody>
            {battle.cards.map((c) => (
              <tr key={c.name}>
                <td>
                  {c.count}× {c.name}
                  <small>
                    {c.school}
                    {c.measured ? ' · scanned' : ''}
                  </small>
                </td>
                <td>{c.cost}</td>
                <td>
                  {c.effect}
                  {c.bonus > 0 && <small>+{c.bonus}% included</small>}
                </td>
                <td>{c.fizzle}%</td>
                <td>{Math.round(c.draw * 100)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
        <small>
          Draw counts at least one copy in the opening hand. Unscanned spells use starter estimates.
          Heartbeat is reserved and never cast.
        </small>
      </details>
      <details>
        <summary>{opponent} · possible attacks</summary>
        {battle.learning && (
          <p>
            {battle.learning.hits} incoming hits · {battle.learning.ambiguous} with multiple matches ·{' '}
            {battle.learning.unknown} unresolved
            {battle.learning.starts && (
              <>
                {' '}
                · {Object.values(battle.learning.starts).reduce((n, count) => n + count, 0)} observed
                openings
              </>
            )}
            {battle.learning.unavailable && ' · History unavailable'}
            {battle.learning.wikiHP && battle.learning.wikiHP !== enemyHP && (
              <>
                <br />
                Wiki lists {battle.learning.wikiHP} HP. Questing requires {enemyHP} max HP in battle.
              </>
            )}
          </p>
        )}
        <table>
          <thead>
            <tr>
              <th>Spell</th>
              <th>Pips</th>
              <th>Base hit</th>
              <th>Accuracy</th>
              <th>Resist</th>
              {battle.learning && <th>Opening</th>}
            </tr>
          </thead>
          <tbody>
            {battle.enemy?.map((c) => (
              <tr key={c.name}>
                <td>
                  {c.name}
                  {battle.learning && (
                    <small>
                      {c.perPip
                        ? 'Natural hit'
                        : c.school ||
                          (battle.learning.listed.includes(c.name) ? 'Wiki' : 'Starter estimate')}
                    </small>
                  )}
                </td>
                <td>{c.perPip ? 'All' : c.cost}</td>
                <td>{c.perPip ? c.damage.split('–')[0] + ' / pip' : c.damage}</td>
                <td>{c.accuracy}%</td>
                <td>{c.resist}%</td>
                {battle.learning && (
                  <td>
                    {battle.learning.opening[c.name] == null
                      ? '—'
                      : percent(battle.learning.opening[c.name])}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        <small>
          {battle.learning ? (
            <>
              Opening shows relative chances among direct hits at {battle.learning.openingPips ?? 1}{' '}
              starting pip(s). Damage can match multiple spells. The separate stress check won{' '}
              {percent(battle.stress)} or more in both turn orders.
            </>
          ) : (
            'The enemy hand is hidden. Resist comes from your Character book.'
          )}
        </small>
      </details>
    </div>
  )
}

function Questing({ data }) {
  return (
    <>
      <Section name="Questing" />
      <div className="scroll">
        {data.battle ? (
          <BattleReport battle={data.battle} />
        ) : (
          <div className="questArt">
            <Dial small />
            <Emblem name="Questing" />
          </div>
        )}
        {data.creatures?.length > 0 && <Bestiary names={data.creatures} />}
        <h3>{data.battle ? 'Quest activity' : 'Follow the Quest Helper arrow'}</h3>
        {!data.battle && (
          <p>
            Questing matches the enemy and location to the local guide and simulates both turn orders. It
            can temporarily adjust Starter Deck item cards for supported solo fights.
          </p>
        )}
        <Log data={data} />
      </div>
      <div className="questNavigate">
        <button
          className="primary"
          disabled={!!data.navigationBlock || !data.wizardId || !data.action}
          onClick={() => send('navigate', data.wizardId)}
        >
          <Navigation size={17} /> Navigate to Quest Destination
        </button>
        <small>{data.navigationBlock || 'Movement only. Stops before talking to the quest NPC.'}</small>
      </div>
      <Launch data={data} hint={data.hint} />
    </>
  )
}

export { Home, Trivia, Garden, Questing }
