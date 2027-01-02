import React, { useEffect, useLayoutEffect, useState, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Settings,
  ChevronRight,
  ChevronLeft,
  Play,
  Square,
  Check,
  RefreshCw,
  ShieldCheck,
  Minus,
  Plus,
  LogOut,
  Bell,
  ArrowRight,
  WifiOff,
  Navigation as CompassArrow,
  Camera,
} from 'lucide-react'
import { XPBar, xpForecast } from '../xp-bar'
import { Sigil } from './art'
import { GardenBudget, MoonTrail, Growth, QuizGems, TriviaStreak } from '../overview'
import { HomeBanner, StartGame, Wallet } from '../home'
import { Countdown } from '../ui'
import { Emblem } from '../emblems'
import { Medallion } from '../currency'
import { elderEstimated, GardenArt } from '../garden-art'
import { SnackBalance, SnackInventory, SnackSummary } from '../snack-balance'
import { HatchClock, useHatchWait } from '../hatch'
import { Entry, Journal } from '../timeline'
import { ActionSheet, DetailPage } from './gestures'
import './phone.css'

const initialCode = new URLSearchParams(location.hash.slice(1)).get('pair') || ''
if (location.hash) history.replaceState(null, '', '/')
const tabs = ['Home', 'Questing', 'Activity', 'Game', 'Settings']
const confirmations = {
  startGame: 'Start W101',
  playAll: 'Play All',
  exit: 'Save & Exit',
  energy: 'Save settings',
  goal: 'Switch goal',
  preview: 'Preview training',
  skip: 'Skip once',
  scan: 'Scan pets',
  gardening: 'Check garden',
  trivia: 'Start trivia',
  questing: 'Start Questing',
  navigate: 'Navigate',
  gear: 'Scan gear',
}

function ActionIcon({ name }) {
  if (
    [
      'train',
      'scan',
      'preview',
      'skip',
      'kiosk',
      'petStep',
      'goal',
      'hatchEgg',
      'checkTalents',
    ].includes(name)
  )
    return <Emblem name="Pets" />
  if (['gardening', 'auto', 'quit'].includes(name)) return <Emblem name="Gardening" />
  if (name === 'trivia') return <Emblem name="Trivia" />
  if (name === 'navigate') return <CompassArrow />
  if (name === 'questing') return <Emblem name="Questing" />
  return <Sigil />
}

function DockIcon({ name }) {
  if (name === 'Activity') return <Journal />
  if (name === 'Settings')
    return (
      <Medallion
        className="emblem"
        enamel={['#594729', '#2c221b', '#140f0b']}
        face={['#fffabe', '#ffce68', '#cc7834']}
      >
        <Settings x="12" y="12" width="40" height="40" color="#ffe1a1" />
      </Medallion>
    )
  return <Emblem compact name={name === 'Game' ? 'Gear' : name} />
}
const clock = (t) => new Date(t).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
const day = (t) => new Date(t).toLocaleDateString([], { month: 'short', day: 'numeric' })
const stamp = (t) => (t ? day(t * 1000) + ' · ' + clock(t * 1000) : 'No estimate yet')
const wait = (t) => {
  if (!t) return '—'
  const m = Math.max(0, Math.ceil((t * 1000 - Date.now()) / 60000))
  return (
    [
      m >= 1440 && Math.floor(m / 1440) + 'd',
      m % 1440 >= 60 && Math.floor((m % 1440) / 60) + 'h',
      m < 1440 && m % 60 > 0 && (m % 60) + 'm',
    ]
      .filter(Boolean)
      .join(' ') || 'Now'
  )
}
const gameLabel = {
  closed: 'Game closed',
  client: 'Game open',
  multiple: 'Multiple games',
  launcher: 'Launcher open',
  unknown: 'Game unknown',
  background: 'Game open',
  focused: 'Game open',
}
async function api(route, data = {}) {
  const res = await fetch('/' + route, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Wizard': '1' },
    body: JSON.stringify(data),
    cache: 'no-store',
    signal: AbortSignal.timeout(10000),
  })
  if (res.ok && route === 'image') return res.blob()
  const json = await res.json()
  if (!res.ok)
    throw Object.assign(new Error(json.error || 'Check your PC connection.'), { status: res.status })
  return json
}
async function preview(id, show) {
  try {
    const blob = await api('image', { id })
    const reader = new FileReader()
    reader.onload = () => show(reader.result)
    reader.readAsDataURL(blob)
  } catch {
    show('')
  }
}
const Sheet = ({ children }) => <section className="sheet">{children}</section>
function Row({ label, children }) {
  return (
    <div className="row">
      <span>{label}</span>
      <b>{children}</b>
    </div>
  )
}
function Switch({ label, checked, change, disabled }) {
  return (
    <button
      className="row"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => change(!checked)}
    >
      {label}
      <span className="switch" />
    </button>
  )
}
function Select({ label, value, options, change, disabled }) {
  return (
    <label className="row">
      {label}
      <select value={value} disabled={disabled} onChange={(e) => change(e.target.value)}>
        {options.map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </select>
      <ChevronRight aria-hidden="true" size={16} />
    </label>
  )
}
function Run({ children, disabled, onClick }) {
  if (disabled) return null
  return (
    <button className="ruby" onClick={onClick}>
      <Play fill="currentColor" size={15} />
      {children}
    </button>
  )
}
function Pair({ pair, connecting, error }) {
  const [code, set] = useState(initialCode)
  return (
    <div className="pair">
      <MoonTrail />
      <Sigil />
      <h1>Wizard Companion</h1>
      <Sheet>
        <h2>Pair your phone</h2>
        <p>
          In the PC launcher, open Settings → Phone access. Enter the 10-digit code to link this browser.
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            pair(code)
          }}
        >
          <input
            aria-label="Pairing code"
            placeholder="00000 00000"
            autoComplete="one-time-code"
            inputMode="numeric"
            value={code}
            onChange={(e) => set(e.target.value.replace(/\D/g, '').slice(0, 10))}
          />
          <button className="ruby" disabled={connecting || !/^\d{10}$/.test(code)}>
            Pair this phone <ArrowRight size={18} />
          </button>
        </form>
        {error && <p role="alert">{error}</p>}
      </Sheet>
      <p>
        <ShieldCheck size={16} /> Only one browser can be paired at a time.
      </p>
    </div>
  )
}
function Readout({ bot, d }) {
  const pet = d.energy.pet
  if (bot === 'Gardening' && d.garden.plant)
    return <Growth stage={d.garden.plant.stage} fraction={d.garden.progress} />
  if (bot === 'Trivia' && d.trivia?.total)
    return <QuizGems row={{ fraction: d.trivia.done / d.trivia.total, segments: d.trivia.total }} />
  if (bot === 'Pets' && pet?.total) return <XPBar forecast={xpForecast(pet, trainingLimit(d))} />
  return null
}

function trainingLimit({ energy, garden, pets }) {
  if (!energy.enabled || energy.warning || garden.warning || !pets.train || pets.route !== 'train')
    return 0
  return energy.pet?.runsNow || 0
}

function chooseTraining(d, ask, runs) {
  ask('train', { id: d.pets.train, runs }, 'Train ' + d.energy.pet.name + '?', d.pets.retryNote)
}

function RunPicker({ n, limit, set }) {
  return (
    <div className="row">
      <b>Training runs</b>
      <div className="stepper">
        <button aria-label="Fewer" disabled={n <= 1} onClick={() => set(n - 1)}>
          <Minus />
        </button>
        <output aria-live="polite">{n}</output>
        <button aria-label="More" disabled={n >= limit} onClick={() => set(n + 1)}>
          <Plus />
        </button>
      </div>
    </div>
  )
}

function startGame(ask) {
  ask('startGame', null, 'Start W101?', 'Sign in on your PC and stop at character selection.')
}

function launchQuest(ask) {
  ask('questing', null, 'Start Questing?', 'Follow the current Quest Helper arrow.')
}

function Home({ d, go, ask, send, locked }) {
  const limit = trainingLimit(d)
  const { garden: g, trivia: q, energy: e, pets: p } = d
  const cooling = useHatchWait(p.hatchTimer)
  const step = d.playAll?.petStep
  const scan = !p.collection.length && !step
  const train = e.pet,
    latest = d.timeline[0]
  const bots = [
    [
      'Gardening',
      'Gardening',
      elderEstimated(g.plant?.stage, g.progress) ? 'Elder (est.)' : g.plant?.stage || 'No scan',
      g.urgent ? 'Check now' : g.due ? 'Check in ' + wait(g.due) : 'Open garden',
      g.action
        ? () =>
            ask(
              'gardening',
              null,
              'Run gardening?',
              'Check plants and tend the garden. This can spend energy.',
            )
        : null,
    ],
    [
      'Pets',
      'Pets',
      cooling && step
        ? step.label + ' · ' + step.name
        : step?.name || train?.name || p.name || p.collection.length + ' pets',
      scan
        ? 'Scan collection'
        : step
          ? step.label
          : limit
            ? limit + (limit === 1 ? ' run ready' : ' runs ready')
            : train?.runsNow === 0
              ? '0 runs ready'
              : 'Open guide',
      scan
        ? () => ask('scan', null, 'Scan pets?', 'Open or resume Wizard101 and read your pet collection.')
        : step
          ? () => ask('petStep', step.id, step.label + ' · ' + step.name + '?', step.hint)
          : limit
            ? () => chooseTraining(d, ask, limit)
            : null,
    ],
    [
      'Trivia',
      'Trivia',
      q ? q.done + '/' + q.total + ' quizzes' : 'Check progress',
      q?.reset ? 'Reset in ' + wait(q.reset) : 'Daily rewards',
      q && !q.reset && q.done < q.total
        ? () => ask('trivia', null, 'Start trivia?', 'Chrome will open on your PC.')
        : null,
    ],
    ['Questing', 'Questing', 'Follow quest arrow', gameLabel[d.game], () => launchQuest(ask)],
  ]
  return (
    <>
      <HomeBanner
        profiles={d.profiles}
        mobile
        choose={!locked && ((id) => send({ ticket: d.ticket, name: 'wizard', value: id }))}
        energy={e}
        gardenRow={{ deadline: g.due, tone: g.urgent ? 'warning' : '', status: g.label }}
        reset={q?.reset}
        hatch={p.hatchTimer}
        go={go}
        queue={d.playAll}
        startGame={['closed', 'launcher'].includes(d.game) && (() => startGame(ask))}
        locked={locked || !!d.wizardBlock}
        open={() => go('Energy')}
        run={(order) =>
          ask(
            'playAll',
            step?.id ?? null,
            'Play All?',
            order +
              '. ' +
              [
                d.playAll.garden && 'Gardening can spend energy.',
                d.playAll.garden &&
                  e.enabled &&
                  e.pet &&
                  'Training depends on the energy left after care.',
                !d.playAll.garden &&
                  d.playAll.runs > 0 &&
                  'Train ' +
                    e.pet.name +
                    ' for up to ' +
                    d.playAll.runs +
                    (d.playAll.runs === 1 ? ' run.' : ' runs.'),
                d.playAll.runs > 0 && p.retryNote,
                step && step.name + '. ' + step.hint,
                d.playAll.trivia && 'Trivia opens Chrome on your PC.',
              ]
                .filter(Boolean)
                .join(' '),
          )
        }
      />
      <section className="bots" aria-label="Bots">
        {bots.map(([bot, title, a, b, play]) => (
          <div className="bot" key={bot}>
            <button className="openBot" onClick={() => go(bot)}>
              <Emblem name={bot} />
              <span className="name">
                <b>{title}</b>
                {bot === 'Trivia' && <TriviaStreak streak={q?.streak} compact />}
                <small>
                  {a}
                  {bot === 'Gardening' && !g.warning && <GardenBudget energy={e} />}
                </small>
              </span>
              {bot === 'Pets' && cooling && !train?.total ? (
                <HatchClock compact timer={p.hatchTimer} />
              ) : (
                <span className="readout">
                  <Readout bot={bot} d={d} />
                  <small
                    className={
                      bot === 'Gardening' && g.urgent
                        ? 'urgent'
                        : bot === 'Questing' && d.game === 'client'
                          ? 'activeGame'
                          : ''
                    }
                  >
                    {b}
                  </small>
                </span>
              )}
              {(!play || locked || (d.wizardBlock && bot !== 'Trivia')) && <ChevronRight size={17} />}
            </button>
            {play && !locked && (!d.wizardBlock || bot === 'Trivia') && (
              <button className="play" aria-label={'Run ' + title} onClick={play}>
                <Play size={14} fill="currentColor" />
              </button>
            )}
          </div>
        ))}
      </section>
      <button className="recent" onClick={() => go('Activity')}>
        <Journal />
        <span>
          <b>Recent activity</b>
          <small>
            {latest
              ? latest.title + ' · ' + latest.status + ' · ' + day(latest.at) + ' ' + clock(latest.at)
              : 'View journal'}
          </small>
        </span>
        <ChevronRight size={17} />
      </button>
      {d.canExit && (
        <button
          className="exit"
          disabled={locked}
          onClick={() =>
            ask(
              'exit',
              null,
              'Save & Exit?',
              'Save balances and close Wizard101 through the standard exit route.',
            )
          }
        >
          Save & Exit <LogOut size={16} />
        </button>
      )}
    </>
  )
}

function Garden({ d, ask, locked }) {
  const g = d.garden,
    p = g.plant,
    e = d.energy
  const estimated = elderEstimated(p?.stage, g.progress)
  const stage = estimated ? 'Elder' : p?.stage
  return (
    <>
      <div className="gardenHero">
        <GardenArt
          stage={stage}
          percent={p ? 100 * g.progress : null}
          needsCare={g.urgent && stage !== 'Elder'}
        />
        <div>
          <div className="label">Couch Potatoes</div>
          <h2>{estimated ? 'Elder (est.)' : stage || 'No scan'}</h2>
          <small>
            {estimated
              ? 'Last scan · Mature'
              : p
                ? Math.floor(g.progress * 100) + '% to Elder'
                : 'Waiting for a scan'}
          </small>
        </div>
      </div>
      <Sheet>
        <Row label={g.urgent ? 'Attention' : 'Next visit'}>{g.urgent ? g.label : stamp(g.due)}</Row>
        <Row label="Needs">{p?.condition || p?.needs?.join(', ') || 'Unknown'}</Row>
        <Row label="Pests">{p?.pests || 'Unknown'}</Row>
        <Row label={e.gardenAction === 'replant' ? 'Replant budget' : 'Care budget'}>
          {e.reserve} energy
        </Row>
        <Row label="Last scan">{stamp(p?.observed_at)}</Row>
      </Sheet>
      {g.snacks && (
        <details>
          <summary className="snackHeading">
            <small>
              <SnackSummary balance={g.snacks} />
            </small>
            Mega snack balance
          </summary>
          <SnackBalance balance={g.snacks} />
        </details>
      )}
      <Sheet>
        <h2 className="label">Schedule</h2>
        <Switch
          label="Automatic visits"
          checked={g.auto}
          disabled={locked}
          change={(v) =>
            ask(
              'auto',
              v,
              (v ? 'Enable' : 'Pause') + ' automatic visits?',
              'Changes the schedule on your PC.',
            )
          }
        />
        {g.auto && (
          <>
            <Row label="Status">{g.reason}</Row>
            <Switch
              label="Quit after success"
              checked={g.quit}
              disabled={locked}
              change={(v) =>
                ask(
                  'quit',
                  v,
                  'Change auto-quit?',
                  'Only after successful scheduled runs that opened the game.',
                )
              }
            />
          </>
        )}
      </Sheet>
      <Run
        disabled={locked || !g.action}
        onClick={() =>
          ask(
            'gardening',
            null,
            'Check now?',
            'Care spells or replanting may spend energy. The launcher will review the current plot.',
          )
        }
      >
        Check now
      </Run>
    </>
  )
}

function Pets({ d, ask, locked }) {
  const { energy: e, pets: p } = d,
    t = e.pet,
    limit = trainingLimit(d)
  const [chosen, set] = useState(null)
  const cooling = useHatchWait(p.hatchTimer)
  const waiting = cooling && p.route === 'kiosk'
  const n = Math.min(limit, chosen ?? limit)
  const eta = t?.milestones?.[t.nextStage]
  const payload = { id: p.train, runs: n }
  return (
    <>
      {p.goals.length > 0 && (
        <Sheet>
          <Select
            label="Goal"
            value={p.goal}
            options={p.goals}
            disabled={locked}
            change={(x) => ask('goal', x, 'Switch pet goal?', x)}
          />
        </Sheet>
      )}
      <Sheet>
        {waiting ? (
          <div className="hatchFocus">
            <HatchClock timer={p.hatchTimer} />
            <h2>Hatch with {p.name}</h2>
          </div>
        ) : (
          <div className="pet">
            {t && p.portrait ? <img src={p.portrait} alt="" /> : <Emblem name="Pets" />}
            <div>
              <h2>{t?.name || p.name || 'Pet Guide'}</h2>
              <small>
                {p.talentChecks?.includes(p.name)
                  ? 'Check talents'
                  : t
                    ? t.age + ' → ' + t.nextStage
                    : p.egg
                      ? p.egg.parent + ' × ' + p.egg.donor
                      : p.route === 'kiosk'
                        ? 'Find a kiosk partner'
                        : p.route || 'Scan your collection'}
              </small>
            </div>
          </div>
        )}
        {p.egg && (
          <Run
            disabled={locked}
            onClick={() =>
              ask(
                'hatchEgg',
                p.egg.eggId,
                p.egg.limit ? 'Hatch ' + p.name + '?' : 'Check ' + p.name + '?',
                (p.egg.limit
                  ? 'Spend up to ' +
                    p.egg.limit.toLocaleString() +
                    ' gold to hatch this egg and scan the baby.'
                  : 'Read both talent views. No gold spent.') +
                  ' Train a matching baby automatically within the energy budget.',
              )
            }
          >
            {p.egg.limit ? 'Hatch egg' : 'Check pet'}
          </Run>
        )}
        {cooling && !waiting && (
          <Row label="Hatching slot">
            <HatchClock compact timer={p.hatchTimer} />
          </Row>
        )}
        {p.checkId && (
          <Run
            disabled={locked}
            onClick={() =>
              ask(
                'checkTalents',
                p.checkId,
                'Check ' + p.name + ' in Wizard101?',
                'Read both talent views. ' + p.retryNote,
              )
            }
          >
            View pet
          </Run>
        )}
        {p.talentChecks?.map((name, i) =>
          p.checkId && name === p.name ? null : (
            <p key={i}>
              Training paused for {name}. Finish the reveal in Wizard101, then{' '}
              {p.watch ? 'open Pets → Talents for this pet.' : 'scan your collection.'}
            </p>
          ),
        )}
        {t && (
          <>
            <XPBar forecast={xpForecast(t, limit)} />
            <Row label={t.nextStage}>
              {t.xp.toLocaleString()} / {t.total.toLocaleString()} XP
            </Row>
            <Row label={'Est. ' + t.nextStage}>{eta ? stamp(eta.at) : 'Waiting for readings'}</Row>
            {t.nextSnack && (
              <Row label="Est. next snack">
                {t.nextSnack.name} · ~{t.nextSnack.xp} XP
              </Row>
            )}
            <Row label="Garden reserve">{e.reserve} energy</Row>
          </>
        )}
      </Sheet>
      {p.train && t && !locked && (
        <Sheet>
          {limit > 0 && <RunPicker n={n} limit={limit} set={set} />}
          <Run disabled={!n} onClick={() => chooseTraining(d, ask, n)}>
            Train · {t.runCosts?.[n - 1] ?? n * t.perFeed} energy
          </Run>
          {!limit && (
            <p>
              {e.warning ||
                (d.garden.warning && 'Check the garden before training.') ||
                (!e.enabled && 'Energy monitoring is off.') ||
                (eta?.first > Date.now() / 1000 && 'Next run in ' + wait(eta.first)) ||
                'No runs available. Check energy and garden readings.'}
            </p>
          )}
          {limit > 0 && (
            <details>
              <summary>Training options</summary>
              <div className="duo">
                <button
                  onClick={() =>
                    ask(
                      'preview',
                      payload,
                      'Preview training?',
                      'Equip this pet and stop at game selection.',
                    )
                  }
                >
                  Preview
                </button>
                <button
                  onClick={() =>
                    ask('skip', payload, 'Skip once?', t.perFeed + ' energy. Stops before feeding.')
                  }
                >
                  Skip once
                </button>
              </div>
            </details>
          )}
        </Sheet>
      )}
      {!locked && !cooling && p.partner && p.hatchGold && (
        <button
          className="quiet"
          onClick={() =>
            ask(
              'kiosk',
              { id: p.partner, gold: p.hatchGold, earlyLimit: p.earlyLimit },
              'Find a partner and hatch?',
              `A perfect match for ${p.name} will automatically hatch for ${p.hatchGold.toLocaleString()} gold plus up to ${p.earlyLimit.toLocaleString()} for the early hatch. A matching baby trains automatically within the energy budget.`,
            )
          }
        >
          Find Partner <ChevronRight size={15} />
        </button>
      )}
      <SnackInventory stock={p.snacks} mobile />
      <h2>
        Collection · {p.collection.length}
        {!!p.eggs?.length && ` + ${p.eggs.length} egg${p.eggs.length === 1 ? '' : 's'}`}
      </h2>
      <Sheet>
        <Switch
          label="Auto-update pets"
          checked={p.watch}
          disabled={locked}
          change={(v) => ask('watch', v, 'Change auto-update?', 'Applies to pet readings on the PC.')}
        />
        {!locked && (
          <button
            className="quiet"
            onClick={() =>
              ask('scan', null, 'Scan pets?', 'Open or resume Wizard101 and read your pet collection.')
            }
          >
            <RefreshCw size={16} /> Scan collection
          </button>
        )}
        {p.eggs?.map((egg) => (
          <details key={egg.observed}>
            <summary>
              {egg.name} ·{' '}
              {!egg.submitted && egg.ready * 1000 > Date.now() ? 'Unhatched' : 'Scan to verify'}
            </summary>
            <p>
              {egg.kind} · {egg.parent} × {egg.donor}
            </p>
            <p>Hatch timer · {new Date(egg.ready * 1000).toLocaleString()}</p>
          </details>
        ))}
        {p.collection.map((pet, i) => (
          <details key={i}>
            <summary>
              {pet.name} · {pet.age}
            </summary>
            <p>
              {pet.body} · {pet.xp}
            </p>
            <p>{pet.talents.join(' · ')}</p>
          </details>
        ))}
      </Sheet>
    </>
  )
}
function RepairJournal({ repairs, ask, locked }) {
  const [selected, select] = useState(null)
  const latest = repairs.history[0]
  return (
    <section className="repairJournal">
      <div className="label">✦ &nbsp; Codex repair journal</div>
      <Switch
        label="Automatic repairs"
        checked={repairs.enabled}
        disabled={locked || latest?.phase === 'Publishing'}
        change={(v) =>
          ask(
            'repairs',
            v,
            v ? 'Enable automatic repairs?' : 'Turn off automatic repairs?',
            v
              ? 'Codex receives a filtered run report and, when available, a cropped game view. A tested wait adjustment can restart the launcher, retry once and publish a successful fix to GitHub.'
              : 'Cancel pending repairs and leave new failures for you to review. A run already in progress will finish.',
          )
        }
      />
      {!latest && (
        <div className="repairEmpty">
          <span aria-hidden="true">✧</span>
          <strong>No repairs yet</strong>
          <p>
            {repairs.enabled
              ? 'If a run fails, follow the diagnosis, checks and outcome here.'
              : 'Turn on automatic repairs to have Codex investigate failed runs.'}
          </p>
        </div>
      )}
      {repairs.history.map((item, i) => {
        const expanded = (selected ?? latest?.id) === item.id
        const live = !i && repairs.busy
        const status = item.phase === 'Review' ? 'Needs review' : item.phase
        return (
          <article key={item.id} className={'repairEntry ' + (live ? 'live' : item.phase)}>
            <button aria-expanded={expanded} onClick={() => select(expanded ? '' : item.id)}>
              <span>
                <strong>{item.task}</strong>
                <small>{stamp(item.at)}</small>
              </span>
              <b>{status}</b>
              <span aria-hidden="true">{expanded ? '−' : '+'}</span>
            </button>
            {expanded && (
              <ol aria-live={live ? 'polite' : undefined}>
                {item.steps.map((step, j) => (
                  <li key={j}>
                    <strong>{step.phase}</strong>
                    <time>{clock(step.at * 1000)}</time>
                    <p>{step.text}</p>
                  </li>
                ))}
              </ol>
            )}
          </article>
        )
      })}
    </section>
  )
}
function History({ d, go, ask, locked }) {
  const [repairs, showRepairs] = useState(false)
  const [issues, set] = useState(false),
    [active, open] = useState(null),
    [count, more] = useState(10)
  const list = d.timeline.filter((r) => !issues || r.status !== 'Done')
  return (
    <div className="timeline">
      {!issues && !repairs && (
        <Sheet>
          <div className="label">Coming up</div>
          {[
            [d.garden.due, 'Gardening', 'Garden visit'],
            [d.trivia?.reset, 'Trivia', 'Trivia reset'],
            [
              d.energy.pet?.milestones?.[d.energy.pet.nextStage]?.at,
              'Pets',
              'Est. ' + d.energy.pet?.nextStage,
            ],
          ]
            .filter(([at]) => at)
            .sort((a, b) => a[0] - b[0])
            .map(([at, k, label]) => (
              <button key={k} className="row" onClick={() => go(k)}>
                {label}
                <b>{stamp(at)}</b>
              </button>
            ))}
          {d.garden.urgent && (
            <button className="row" onClick={() => go('Gardening')}>
              Garden check <b>Now</b>
            </button>
          )}
        </Sheet>
      )}
      <div className="runFilters">
        {(d.repairs ? ['All runs', 'Issues', 'Repairs'] : ['All runs', 'Issues']).map((s, i) => (
          <button
            key={s}
            aria-pressed={repairs ? i === 2 : i === Number(issues)}
            onClick={() => {
              showRepairs(i === 2)
              set(i === 1)
              more(10)
              open(null)
            }}
          >
            {s}
            {i === 2 && d.repairs?.busy && (
              <span className="repairDot" aria-label="Repair in progress" />
            )}
          </button>
        ))}
      </div>
      {repairs && d.repairs ? (
        <RepairJournal repairs={d.repairs} ask={ask} locked={locked} />
      ) : (
        <>
          {list.slice(0, count).map((run, i) => (
            <React.Fragment key={run.id}>
              {(!i || new Date(list[i - 1].at).toDateString() !== new Date(run.at).toDateString()) && (
                <h3 className="dayLabel label">
                  {new Date(run.at).toLocaleDateString([], {
                    weekday: 'long',
                    month: 'short',
                    day: 'numeric',
                  })}
                </h3>
              )}
              <Entry
                run={run}
                open={active === run.id}
                toggle={() => open(active === run.id ? null : run.id)}
                preview={preview}
              />
              {active === run.id && run.status !== 'Done' && run.bot !== 'Farming' && (
                <button
                  className="quiet"
                  onClick={() => go(['Gear', 'Home'].includes(run.bot) ? 'Game' : run.bot)}
                >
                  Review before retrying
                </button>
              )}
            </React.Fragment>
          ))}
          {!list.length && (
            <p>{issues ? 'No issues in recent runs.' : 'Completed runs will appear here.'}</p>
          )}
          {count < list.length && (
            <button className="olderRuns" onClick={() => more(count + 10)}>
              Show older runs
            </button>
          )}
        </>
      )}
    </div>
  )
}
function Game({ d, ask, locked }) {
  const [on, toggle] = useState(false),
    [image, set] = useState(''),
    [message, note] = useState('')
  useEffect(() => {
    if (!on) return
    let timer,
      last,
      closed = false
    async function tick() {
      try {
        if (document.hidden) return
        const blob = await api('image')
        if (closed) return
        if (last) URL.revokeObjectURL(last)
        last = URL.createObjectURL(blob)
        set(last)
        note('')
      } catch (e) {
        set('')
        note(e.message)
      } finally {
        if (!closed) timer = setTimeout(tick, 3000)
      }
    }
    tick()
    return () => {
      closed = true
      clearTimeout(timer)
      if (last) URL.revokeObjectURL(last)
    }
  }, [on])
  return (
    <>
      <Sheet>
        <Row label="Wizard101">{gameLabel[d.game]}</Row>
        {on && image ? (
          <img className="preview" alt="Wizard101 game window" src={image} />
        ) : (
          <div className="screen">
            <Camera size={37} />
            <p>{on ? message || 'Checking the game…' : 'See the active game window here.'}</p>
          </div>
        )}
        <button
          className="quiet"
          onClick={() => {
            toggle(!on)
            set('')
          }}
        >
          {on ? 'Hide preview' : 'Show game preview'}
        </button>
        <p>
          Refreshes every three seconds while visible. Only the foreground game window can be viewed.
        </p>
      </Sheet>
      {['closed', 'launcher'].includes(d.game) && (
        <StartGame disabled={locked} onClick={() => startGame(ask)} />
      )}
      {d.canExit && (
        <Run
          disabled={locked}
          onClick={() => ask('exit', null, 'Save & Exit?', 'Save your balances and close Wizard101.')}
        >
          Save & Exit
        </Run>
      )}
      <h2>Equipment sets</h2>
      <Sheet>
        {d.gear.map((s, i) => (
          <Row key={i} label={'Ctrl + ' + (i + 1)}>
            {s}
          </Row>
        ))}
        {!locked && d.game === 'client' && (
          <button
            className="quiet"
            onClick={() =>
              ask(
                'gear',
                null,
                'Scan gear?',
                'You’ll need to hover each set on the PC, then review the scan there.',
              )
            }
          >
            Scan gear on PC
          </button>
        )}
      </Sheet>
    </>
  )
}
function SettingsPage({ d, ask, locked, alerts, light, theme }) {
  return (
    <>
      <Sheet>
        <Switch label="Parchment theme" checked={light} change={theme} />
        <button className="row" onClick={alerts}>
          <span className="alertName">
            <Bell size={17} /> Run alerts
          </span>{' '}
          <b>{d.alerts ? 'Turn off' : 'Enable'}</b>
        </button>
        {d.pushError && <p>Notification delivery failed. Turn alerts off and back on.</p>}
        <p>
          For alerts on iPhone, add this page to your Home Screen and open it from there before enabling.
        </p>
      </Sheet>
      <h2>Energy</h2>
      <Energy d={d} ask={ask} locked={locked} />
      <Sheet>
        <p>
          To disconnect your phone, open Settings → Phone access → Turn off & unpair on your PC. Pairing
          lasts 30 days.
        </p>
      </Sheet>
    </>
  )
}
function Energy({ d, ask, locked }) {
  const e = d.energy
  const update = (k, v) =>
    ask(
      'energy',
      { [k]: v },
      'Update energy settings?',
      'This changes the PC’s training allowance and forecasts.',
    )
  return (
    <>
      <Sheet>
        <Row label={e.live ? 'Live energy' : 'Estimated energy'}>
          {e.current == null ? '—' : e.cap ? e.current + ' / ' + e.cap : e.value + ' last seen'}
        </Row>
        {e.nextAt && (
          <Row label={e.synced ? 'Next point in' : 'Est. next point in'}>
            <Countdown end={e.nextAt} />
          </Row>
        )}
        <Row label="Full by">
          {e.fullAt ? stamp(e.fullAt) : e.cap && e.current != null ? 'Full' : 'Unknown'}
        </Row>
        <Row label="Available to train">{e.spendable ?? '—'}</Row>
        <Row label="Garden budget">{e.reserve} energy</Row>
        {e.warning && <p>{e.warning}</p>}
      </Sheet>
      <Sheet>
        <h2 className="label">Energy settings</h2>
        <Switch
          label="Energy tracking"
          checked={e.enabled}
          disabled={locked}
          change={(v) => update('enabled', v)}
        />
        <Select
          label="Regeneration"
          options={['10 min', '7.5 min']}
          value={e.rate === 600 ? '10 min' : '7.5 min'}
          change={(s) => update('rate', s === '10 min' ? 600 : 450)}
          disabled={locked}
        />
        <Select
          label="Active gear"
          options={['regular', 'energy']}
          value={e.gear}
          change={(s) => update('gear', s)}
          disabled={locked}
        />
        {['cap', 'plants', 'reserve', 'snack'].map((k, i) => {
          const v = [e.maximum, e.plants, e.careBudget, e.snack][i]
          return (
            <form
              key={k + '-' + v}
              className="row"
              onSubmit={(event) => {
                event.preventDefault()
                update(k, Number(event.target.elements.value.value))
              }}
            >
              <label htmlFor={k}>
                {['Gear maximum', 'Plant count', 'Care reserve', 'Fallback snack XP'][i]}
              </label>
              <input
                id={k}
                name="value"
                type="number"
                defaultValue={v}
                required
                min={[0, 1, 0, 40][i]}
                max={i === 3 ? 50 : 999}
                step={i === 3 ? 5 : 1}
                inputMode="numeric"
              />
              <button aria-label={'Save ' + k} disabled={locked}>
                <Check size={18} />
              </button>
            </form>
          )
        })}
      </Sheet>
    </>
  )
}

function Screen({ page, ...props }) {
  const { d, ask, locked } = props
  if (page === 'Questing')
    return (
      <Sheet>
        <div className="pet">
          <Emblem name="Questing" />
          <div>
            <small>Quest Helper</small>
            <h2>{d.objective || 'Show the Quest Helper in game to see your next objective.'}</h2>
          </div>
        </div>
        <button
          className="ruby navigate"
          disabled={locked || !!d.navigationBlock || !d.profiles?.active}
          onClick={() =>
            ask('navigate', d.profiles.active, 'Navigate to quest destination?',
              'Follow the tracked Talk to quest and stop before interacting.')
          }
        >
          <CompassArrow size={19} /> Navigate to Quest Destination
        </button>
        <small>{d.navigationBlock || 'ML navigation stops at the Talk To NPC. Start Questing also talks and continues.'}</small>
        <Run disabled={locked || !!d.wizardBlock} onClick={() => launchQuest(ask)}>
          Start Questing
        </Run>
      </Sheet>
    )
  if (page === 'Trivia')
    return (
      <>
        <Sheet>
          {d.trivia?.total > 0 && (
            <div className="quizProgress">
              <Emblem name="Trivia" />
              <Readout bot="Trivia" d={d} />
            </div>
          )}
          <Row label="Quizzes completed">
            {d.trivia ? d.trivia.done + ' / ' + d.trivia.total : 'Unknown'}
          </Row>
          {d.trivia?.streak && (
            <Row label="Daily streak">
              <TriviaStreak streak={d.trivia.streak} />
            </Row>
          )}
          <Row label="Estimated reset">{d.trivia?.reset ? stamp(d.trivia.reset) : '—'}</Row>
          <p>
            Keep Chrome available on the PC. Sign-in and CAPTCHA prompts may require your attention
            there.
          </p>
        </Sheet>
        <Run
          disabled={locked || !d.trivia || !!d.trivia.reset || d.trivia.done >= d.trivia.total}
          onClick={() => ask('trivia', null, 'Start trivia?', 'This will use Chrome on your PC.')}
        >
          {d.trivia?.done ? 'Resume trivia' : 'Start trivia'}
        </Run>
      </>
    )
  const View = {
    Home,
    Activity: History,
    Game,
    Settings: SettingsPage,
    Pets,
    Gardening: Garden,
    Energy,
  }[page]
  return <View {...props} />
}
function Navigation(props) {
  const [tab, setTab] = useState('Home')
  const [detail, setDetail] = useState(null)
  const positions = useRef({})
  const content = useRef(null)
  const { d, offline, refresh, send, ask, busy } = props
  const runner = ['Questing', 'Gardening', 'Save & Exit', 'Training', 'Pet scan', 'Kiosk'].includes(d.job)
    ? d.profiles?.wizards.find((wizard) => wizard.id === d.profiles.active)
    : null
  useLayoutEffect(() => {
    content.current.scrollTop = positions.current[tab] || 0
  }, [tab])
  const go = (name) => {
    if (!tabs.includes(name)) {
      setDetail(name)
      return
    }
    if (name !== tab) {
      positions.current[tab] = content.current.scrollTop
      setTab(name)
    } else if (!detail) {
      content.current.scrollTo({
        top: 0,
        behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
      })
    }
    setDetail(null)
  }
  const back = () => setDetail(null)
  const renderPage = (page) => (
    <>
      <header className={page === 'Home' ? 'mast' : undefined}>
        {page === detail && (
          <button className="back" aria-label={'Back to ' + tab} onClick={back}>
            <ChevronLeft size={24} />
          </button>
        )}
        <h1>{{ Home: 'Overview', Pets: 'Pets & training' }[page] || page}</h1>
        <div className="headerStatus">
          {page === 'Home' && <Wallet saved={d.balances} />}
          <small aria-label={offline ? 'Offline' : 'Connected'} className={offline ? 'lost' : 'online'}>
            {offline ? 'Offline' : 'Connected'}
          </small>
        </div>
      </header>
      <main ref={page === tab ? content : null} className={page === 'Home' ? 'overview' : undefined}>
        {offline ? (
          <button className="warning" onClick={refresh}>
            <WifiOff /> Offline · Last known state · Retry
          </button>
        ) : d.job ? (
          <section className="running">
            {runner?.portrait && <img className="runPortrait" src={runner.portrait} alt="" />}
            <div>
              {runner && (
                <strong className="runWizard">
                  {runner.name} · Level {runner.level} {runner.school}
                </strong>
              )}
              <div className="label">
                {d.playAll?.stage ? 'Play All' : 'Running'} · {d.job === 'Play All' ? 'Energy' : d.job}
              </div>
              <span>{d.step || 'Starting…'}</span>
            </div>
            <button
              className="stop"
              disabled={busy}
              onClick={() => send({ ticket: d.ticket, name: 'stop' })}
            >
              <Square size={14} fill="currentColor" /> Stop
            </button>
            {d.prompt && (
              <button
                className="quiet"
                onClick={() =>
                  ask(
                    'ready',
                    null,
                    d.prompt + '?',
                    'Only confirm after completing the prompt on the PC.',
                  )
                }
              >
                {d.prompt}
              </button>
            )}
          </section>
        ) : d.blocked ? (
          <p className="warning">{d.blocked}</p>
        ) : null}

        {d.wizardBlock &&
          !offline &&
          !d.job &&
          !['Settings', 'Activity', 'Game', 'Trivia', 'Questing'].includes(page) && (
            <p className="warning">{d.wizardBlock}</p>
          )}
        <Screen {...props} page={page} go={go} />
      </main>
    </>
  )
  return (
    <>
      <div className="pageStack">
        <div className="phonePage rootPage" key={tab} inert={!!detail}>
          {renderPage(tab)}
        </div>
        {detail && (
          <DetailPage key={detail} back={back}>
            {renderPage(detail)}
          </DetailPage>
        )}
      </div>
      <nav aria-label="Main" style={{ '--tab': tabs.indexOf(tab), '--tabs': tabs.length }}>
        {tabs.map((name) => (
          <button
            key={name}
            aria-label={name}
            onClick={() => go(name)}
            aria-current={tab === name ? 'page' : undefined}
          >
            <DockIcon name={name} />
            <span>{name}</span>
          </button>
        ))}
      </nav>
    </>
  )
}

function App() {
  const [d, set] = useState(null),
    [pending, request] = useState(null),
    [offline, fail] = useState(false),
    [pairing, unpaired] = useState(false),
    [busy, working] = useState(false),
    [error, report] = useState(''),
    [light, theme] = useState(localStorage.theme === 'light')
  const generation = useRef(0),
    refreshing = useRef(false),
    sending = useRef(false)
  async function refresh() {
    const id = ++generation.current
    refreshing.current = true
    try {
      const state = await api('state')
      if (id !== generation.current) return
      request((pending) => {
        if (pending?.ticket !== state.ticket) return null
        if (
          pending.name === 'train' &&
          (pending.value.id !== state.pets.train || pending.value.runs > trainingLimit(state))
        )
          return null
        return pending
      })
      set(state)
      fail(false)
      unpaired(false)
    } catch (e) {
      if (id !== generation.current) return
      if (e.status === 401) {
        set(null)
        request(null)
        unpaired(true)
        fail(false)
      } else {
        request(null)
        fail(true)
      }
    } finally {
      if (id === generation.current) refreshing.current = false
    }
  }
  useEffect(() => {
    refresh()
    const interval = setInterval(() => {
      if (!document.hidden && !sending.current && !refreshing.current) refresh()
    }, 3500)
    const resume = () => {
      if (!document.hidden) refresh()
    }
    document.addEventListener('visibilitychange', resume)
    return () => {
      clearInterval(interval)
      document.removeEventListener('visibilitychange', resume)
    }
  }, [])
  useEffect(() => {
    if (error && !pairing) {
      const id = setTimeout(() => report(''), 4700)
      return () => clearTimeout(id)
    }
  }, [error, pairing])
  useEffect(() => {
    document.querySelector('meta[name="theme-color"]').content = light ? '#fff8ea' : '#231a14'
    localStorage.theme = light ? 'light' : 'dark'
  }, [light])
  async function submit(fn) {
    if (sending.current) return
    sending.current = true
    working(true)
    report('')
    request(null)
    try {
      const result = await fn()
      report(result?.message || '')
    } catch (e) {
      report(e.status ? e.message : 'Connection interrupted. Check activity before retrying.')
    } finally {
      await refresh()
      sending.current = false
      working(false)
    }
  }
  const ask = (name, value, title, detail) => request({ name, value, title, detail, ticket: d.ticket })
  const send = ({ ticket, name, value }) => submit(() => api('action', { ticket, name, value }))
  const alerts = () =>
    submit(async () => {
      if (!('serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window))
        throw Object.assign(new Error('Install the web app on your Home Screen to use notifications.'), {
          status: 1,
        })
      if (!d.alerts && (await Notification.requestPermission()) !== 'granted')
        throw Object.assign(new Error('Allow notifications in your browser settings.'), { status: 1 })
      await navigator.serviceWorker.register('/worker.js')
      const worker = await navigator.serviceWorker.ready
      const old = await worker.pushManager.getSubscription()
      if (old) await old.unsubscribe()
      const subscription = d.alerts
        ? null
        : await worker.pushManager.subscribe({
            userVisibleOnly: true,
            applicationServerKey: d.publicKey,
          })
      await api('alerts', { subscription })
      return { message: d.alerts ? 'Alerts off' : 'Alerts on' }
    })
  const locked = busy || offline || !!d?.job || !!d?.blocked
  return (
    <div className={'phone' + (light ? ' light' : '')}>
      {pairing ? (
        <Pair pair={(code) => submit(() => api('pair', { code }))} connecting={busy} error={error} />
      ) : !d ? (
        <div className="pair">
          <MoonTrail />
          <p>
            {offline
              ? 'Check that your PC is awake and phone access is enabled.'
              : 'Connecting to the launcher…'}
          </p>
          <button className="quiet" onClick={refresh}>
            Reconnect
          </button>
        </div>
      ) : (
        <>
          <Navigation
            key={d.profiles?.active}
            {...{ d, offline, refresh, busy, send, locked, ask, alerts, light, theme }}
          />
          {pending && (
            <ActionSheet
              title={pending.title}
              icon={<ActionIcon name={pending.name} />}
              cancel={() => request(null)}
            >
              {pending.name === 'train' ? (
                <>
                  <RunPicker
                    n={pending.value.runs}
                    limit={trainingLimit(d)}
                    set={(runs) => request({ ...pending, value: { ...pending.value, runs } })}
                  />
                  <p aria-live="polite">
                    Up to{' '}
                    <b>
                      {d.energy.pet.runCosts?.[pending.value.runs - 1] ??
                        pending.value.runs * d.energy.pet.perFeed}{' '}
                      energy
                    </b>
                  </p>
                  <small>
                    Training checks each new talent and the garden reserve before continuing.
                  </small>
                </>
              ) : (
                <p>{pending.detail}</p>
              )}
              <button
                className="ruby"
                disabled={(locked && pending.name === 'train') || busy || offline}
                onClick={() => send(pending)}
              >
                {pending.name === 'train'
                  ? 'Train ' + pending.value.runs + (pending.value.runs === 1 ? ' run' : ' runs')
                  : confirmations[pending.name] || 'Confirm'}
              </button>
            </ActionSheet>
          )}
          {error && (
            <div className="toast" role="status">
              {error}
            </div>
          )}
        </>
      )}
    </div>
  )
}
createRoot(document.querySelector('#root')).render(<App />)
