import React, { useEffect, useState } from 'react'
import { ArrowLeft, Check, ChevronDown, ChevronRight, CircleAlert, Image, Pause, X } from 'lucide-react'
import { backend } from './bridge'
import { Emblem } from './emblems'
import { date, nav, Spark } from './ui'
import './timeline.css'

export function Journal() {
  return (
    <svg className="journalArt" viewBox="0 0 82 70" aria-hidden="true">
      <defs>
        <linearGradient id="binding" x2=".3" y2="1">
          <stop stopColor="#a785f6" />
          <stop offset=".4" stopColor="#6441aa" />
          <stop offset="1" stopColor="#2c1c60" />
        </linearGradient>
        <linearGradient id="feather" x2=".3" y2="1">
          <stop stopColor="#fffcbe" />
          <stop offset=".45" stopColor="#75f9ed" />
          <stop offset="1" stopColor="#2080b9" />
        </linearGradient>
      </defs>
      <g transform="rotate(-12 34 38)" strokeLinejoin="round">
        <path
          d="M12 18Q12 13 18 13H52V61H17Q12 61 12 56Z"
          fill="#52235c"
          stroke="#331627"
          strokeWidth="3"
        />
        <path d="M19 53H51V59H19Q13 56 19 53Z" fill="#ffe3a4" stroke="#a7632d" />
        <path
          d="M13 55V17Q13 13 18 13H53V52H18Q14 52 13 55Z"
          fill="url(#binding)"
          stroke="#ffca66"
          strokeWidth="2"
        />
        <path d="M20 14V51M24 17H49V48H24Z" stroke="#efb35a" fill="none" />
        <path d="M12 21H20M12 44H20" stroke="#ffe795" strokeWidth="3" />
        <path d="M38 22A11 11 0 1 0 45 40A11 11 0 0 1 38 22" fill="#ffdb81" />
        <path d="M31 54V65L35 61L39 65V54" fill="#e3485e" stroke="#722338" />
      </g>
      <path
        d="M44 42Q42 20 71 4L69 19L61 25L68 23Q62 39 44 42Z"
        fill="url(#feather)"
        stroke="#17404f"
        strokeWidth="1.7"
      />
      <path d="M36 54Q50 28 66 12" fill="none" stroke="#ffedaa" strokeWidth="2" />
      <g fill="#fff1a5">
        <Spark x={12} y={12} size={1} />
        <Spark x={66} y={44} size={0.85} delay={-2} />
        <Spark x={40} y={26} size={0.75} />
      </g>
    </svg>
  )
}

const clock = (at) => date(at, { hour: 'numeric', minute: '2-digit' })
const day = (at) => date(at, { month: 'short', day: 'numeric' })
const sameDay = (a, b) => new Date(a).toDateString() === new Date(b).toDateString()
const when = (at) => (sameDay(at, Date.now()) ? '' : day(at) + ' · ') + clock(at)
const tones = { Done: Check, Failed: X, Stopped: Pause, Check: CircleAlert }
const batchSize = 10

export function ActivityLink({ latest, open }) {
  return (
    <button
      className="activityLink"
      onClick={open}
      aria-label="View activity timeline"
      aria-description={latest && [latest.title, latest.status, latest.summary].join(' · ')}
    >
      <Journal />
      <strong>Recent activity</strong>
      {latest ? (
        <>
          <span className={'latestRun tone' + latest.status}>
            {latest.title} · {latest.status}
          </span>
          <time>{when(latest.at)}</time>
        </>
      ) : (
        <span className="grow" />
      )}
      <ChevronRight size={16} />
    </button>
  )
}

function Upcoming({ home }) {
  const e = home.energy,
    p = e.pet,
    next = p?.milestones?.[p.nextStage]
  const events = []
  const garden = home.Gardening
  if (garden?.deadline || garden?.tone === 'warning') {
    const task = e.youngCheck
      ? 'Young check'
      : e.gardenAction === 'replant'
        ? 'Elder check'
        : 'Garden check'
    events.push({
      bot: 'Gardening',
      at: garden.deadline,
      title: task,
      hint: [garden.status, e.gardenAction && !e.youngCheck && e.reserve + ' energy reserved']
        .filter(Boolean)
        .join(' · '),
    })
  }
  if (next)
    events.push({
      bot: 'Pets',
      at: next.at,
      title: p.name + ' → ' + next.stage,
      hint: 'Est. ' + next.runs + (next.runs === 1 ? ' run' : ' runs') + ' · ' + next.energy + ' energy',
    })
  if (home.Trivia?.deadline)
    events.push({ bot: 'Trivia', at: home.Trivia.deadline, title: 'Trivia reset', hint: 'Estimated' })
  if (!events.length) return null
  return (
    <section className="future">
      <h3 className="eyebrow">Coming up</h3>
      {events
        .sort((a, b) => (a.at || 0) - (b.at || 0))
        .map((item) => (
          <button key={item.bot} onClick={() => nav(item.bot)}>
            <Emblem name={item.bot} compact />
            <b>{item.title}</b>
            <small>{item.hint}</small>
            <time>{!item.at || item.at <= Date.now() / 1000 ? 'Now' : when(item.at * 1000)}</time>
          </button>
        ))}
    </section>
  )
}

export function Entry({ run, open, toggle, preview = (id, show) => backend.gardenPreview(id, show) }) {
  const [image, setImage] = useState(null)
  const Icon = tones[run.status] || CircleAlert
  const seconds = run.seconds
  const duration = seconds >= 60 ? Math.floor(seconds / 60) + 'm ' + (seconds % 60) + 's' : seconds + 's'
  const facts = run.details.filter((text) => text && text !== run.summary)
  return (
    <article className={'runEntry tone' + run.status}>
      <button className="runHead" aria-expanded={open} onClick={toggle}>
        <Emblem name={run.bot} compact />
        <span className="grow">
          <span className="runTitle">
            <b>{run.title}</b>
            <span>
              <Icon size={12} strokeWidth={3} />
              {run.status}
            </span>
          </span>
          <small>{run.summary}</small>
        </span>
        <time>{clock(run.at)}</time>
        <ChevronDown size={15} />
      </button>
      {open && (
        <div className="runDetails">
          <small>
            {date(run.at, { month: 'long', day: 'numeric', year: 'numeric' })} · {clock(run.at)}
            {seconds > 0 && ' · ' + duration}
          </small>
          {facts.map((fact, i) => (
            <div key={i}>{fact}</div>
          ))}
          {run.preview &&
            (image === null ? (
              <button onClick={() => preview(run.id, setImage)}>
                <Image size={15} />
                View targeting image
              </button>
            ) : image ? (
              <img src={image} alt="Garden targeting circle at the failed aim check" />
            ) : (
              <small>Image no longer available</small>
            ))}
        </div>
      )}
    </article>
  )
}

export function Timeline({ home, back }) {
  const [issue, filter] = useState(false)
  const [active, expand] = useState(null)
  const [shown, setShown] = useState(batchSize)
  useEffect(() => {
    const close = (e) => {
      if (e.key === 'Escape') active ? expand(null) : back()
    }
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  }, [active, back])
  const runs = (home.timeline || []).filter((r) => !issue || r.status !== 'Done')
  const yesterday = new Date()
  yesterday.setDate(yesterday.getDate() - 1)
  return (
    <div className="timeline enter">
      <header>
        <button className="backButton" aria-label="Back to overview" onClick={back}>
          <ArrowLeft size={15} />
        </button>
        <h1>Activity timeline</h1>
        <Journal />
      </header>
      <div className="scroll" key={String(issue)}>
        {!issue && <Upcoming home={home} />}
        <div className="runFilters" role="group" aria-label="Filter activity">
          {['All runs', 'Issues'].map((label, i) => (
            <button
              key={label}
              aria-pressed={issue === !!i}
              onClick={() => {
                filter(!!i)
                expand(null)
                setShown(batchSize)
              }}
            >
              {label}
            </button>
          ))}
        </div>
        {!runs.length && (
          <p>{issue ? 'No issues in recent runs.' : 'Completed runs will appear here.'}</p>
        )}
        {runs.slice(0, shown).map((run, i) => (
          <React.Fragment key={run.id}>
            {(!i || !sameDay(run.at, runs[i - 1].at)) && (
              <h3 className="dayLabel eyebrow">
                {sameDay(run.at, Date.now())
                  ? 'Today'
                  : sameDay(run.at, yesterday)
                    ? 'Yesterday'
                    : date(run.at, {
                        weekday: 'short',
                        month: 'long',
                        day: 'numeric',
                        ...(new Date(run.at).getFullYear() !== new Date().getFullYear()
                          ? { year: 'numeric' }
                          : {}),
                      })}
              </h3>
            )}
            <Entry
              run={run}
              open={active === run.id}
              toggle={() => expand(active === run.id ? null : run.id)}
            />
          </React.Fragment>
        ))}
        {runs.length > shown && (
          <button className="olderRuns" onClick={() => setShown(shown + batchSize)}>
            Show older runs <ChevronDown size={15} />
          </button>
        )}
      </div>
    </div>
  )
}
