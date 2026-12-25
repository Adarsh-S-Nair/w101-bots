import React, { useState, useRef, useLayoutEffect, useEffect } from 'react'
import {
  PawPrint,
  Egg,
  ArrowLeft,
  ChevronDown,
  ScanLine,
  Search,
  Play,
  ShieldCheck,
  Trash2,
  CircleAlert,
  CircleCheck,
  CircleStop,
} from 'lucide-react'
import { Dropdown, Section, Tabs, Fold, pad } from './ui'
import { icons, send } from './bridge'
import { FamilyTree } from './family'
import { HatchClock, useHatchWait } from './hatch'
import { trainingAllowance, TrainingEstimate } from './energy'

function Dots({ pet }) {
  return (
    <div className="dots" aria-label={pet.matches.length + ' of 5 match'}>
      {Array.from({ length: 5 }, (_, i) => (
        <i
          className={
            'dot ' + (i < pet.matches.length ? 'success' : i < pet.talents.length ? 'error' : 'blank')
          }
          key={i}
        />
      ))}
    </div>
  )
}

function Portrait({ src }) {
  return (
    <div className="portrait">
      {src ? <img src={src} draggable="false" alt="" /> : <PawPrint size={34} />}
      <i />
      <i />
      <i />
      <i />
    </div>
  )
}

function ScanResult({ result }) {
  const { level, title, detail } = result
  const Icon = level === 'error' ? CircleAlert : level === 'warning' ? CircleStop : CircleCheck
  return (
    <div className="scanResult" role={level === 'error' ? 'alert' : 'status'}>
      <Icon size={17} className={level} />
      <div>
        <b className={level}>{title}</b>
        <small>{detail}</small>
      </div>
    </div>
  )
}

function Collection({ p, photos }) {
  const gallery = useRef()
  const pet = p.collection.find((r) => r.selected)
  const offset = useRef(0)
  const positions = useRef(new Map())
  useLayoutEffect(() => {
    const next = new Map()
    for (const el of gallery.current?.querySelectorAll('.pet') || []) {
      const before = positions.current.get(el)
      const pos = [el.offsetLeft, el.offsetTop]
      next.set(el, pos)
      if (before && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
        const dx = before[0] - pos[0],
          dy = before[1] - pos[1]
        if (dx || dy)
          el.animate([{ translate: dx + 'px ' + dy + 'px' }, { translate: '0 0' }], {
            duration: 360,
            easing: 'cubic-bezier(.22,1,.36,1)',
          })
      }
    }
    positions.current = next
  }, [p.collection])
  useEffect(() => {
    const back = (e) => {
      if (pet && e.key === 'Escape') send('back')
    }
    window.addEventListener('keydown', back)
    return () => window.removeEventListener('keydown', back)
  }, [pet])
  useLayoutEffect(() => {
    offset.current = 0
  }, [p.original])
  useLayoutEffect(() => {
    if (gallery.current) gallery.current.scrollTop = offset.current
  }, [pet?.id, p.original])
  if (pet)
    return (
      <>
        <div className="scroll enter">
          <div className="profile">
            <Portrait src={photos[pet.id]} />
            <div className="grow">
              <h2>{pet.name}</h2>
              <p>
                {pet.body} · {pet.age}
              </p>
              <small>
                {pet.experience} ·{' '}
                {pet.socket === 'Empty' || pet.socket === 'Locked' || pet.socket === 'Unknown'
                  ? pet.socket + ' socket'
                  : 'Jewel · ' + pet.socket}
              </small>
            </div>
            {p.valid && <Dots pet={pet} />}
          </div>
          <div className="row">
            <h3>Talents</h3>
            <small>{pet.talents.length} of 5 revealed</small>
          </div>
          {(pet.pool.length ? pet.pool : pet.talents).map((t, i) => {
            const known = pet.talents.includes(t),
              match = pet.matches.some((name) => name.toLowerCase() === t.toLowerCase())
            return (
              <div className="row stat" key={i}>
                <span className={known ? '' : 'muted'}>
                  {pad(i + 1)}　{t}
                </span>
                <small className={known && p.valid ? (match ? 'success' : 'error') : ''}>
                  {!known ? 'Hidden' : !p.valid ? 'Revealed' : match ? 'Matches' : 'Outside goal'}
                </small>
              </div>
            )
          })}
          <Fold title="Stats" summary="Trained / cap · Goal">
            {['Strength', 'Intellect', 'Agility', 'Will', 'Power'].map((v, i) => (
              <div className="row stat" key={v}>
                {v}
                <span>
                  {pet.trained[i]} / {pet.caps[i]}　·　{p.valid ? p.build.caps[i] : '—'}
                </span>
              </div>
            ))}
            {pet.projection && <p>Projected at these caps · {pet.projection}</p>}
            {pet.short?.length > 0 && <p>Below goal · {pet.short.join(', ')}</p>}
            {pet.uncertain && <p>Verify the socket and base stats.</p>}
          </Fold>
          {pet.talents.length < 5 && !!pet.slots?.length && (
            <Fold title="Possible hidden slots">
              {pet.slots.map(([v, s]) => (
                <div className="row stat" key={v}>
                  {v}
                  <span>{s.join(', ') || 'No compatible slot'}</span>
                </div>
              ))}
              <small>Rarity and position alone cannot confirm a talent.</small>
            </Fold>
          )}
        </div>
        <div className="footer">
          <button className="link" onClick={() => send('back')}>
            <ArrowLeft size={15} />
            Collection
          </button>
          <button className="primary" onClick={() => send('tab', 'Guide')}>
            View guide
          </button>
        </div>
      </>
    )
  return (
    <>
      {(!!p.collection.length || !!p.eggs?.length) && p.scanResult && (
        <ScanResult result={p.scanResult} />
      )}
      <div className="scroll" ref={gallery}>
        {p.eggs?.map((egg) => (
          <div className="row setting" key={egg.observed}>
            <Egg size={24} className="warning" />
            <div className="grow">
              <b>{egg.name}</b> · {egg.kind}
              <small>
                {egg.parent} × {egg.donor}
              </small>
            </div>
            <small>
              {egg.submitted
                ? 'Payment attempted · Check pet'
                : egg.ready * 1000 > Date.now()
                  ? 'Unhatched · ' +
                    new Date(egg.ready * 1000).toLocaleTimeString([], {
                      hour: 'numeric',
                      minute: '2-digit',
                    })
                  : 'Timer ended · Scan to verify'}
            </small>
          </div>
        ))}
        {!p.collection.length && !p.eggs?.length && (
          <div className="empty">
            {p.scanResult ? (
              <ScanResult result={p.scanResult} />
            ) : (
              <>
                <ScanLine size={36} />
                <h3>Scan your pets</h3>
                {p.autoUpdate
                  ? 'Open Pets in Wizard101 and pause on a Talents page, or scan your whole collection.'
                  : 'Enter the world with your wizard. The scanner opens Pets for you.'}
              </>
            )}
          </div>
        )}
        {!!p.collection.length && (
          <div className="gallery">
            {p.collection.map((r, i) => (
              <button
                className="pet"
                key={r.id}
                aria-description={
                  r.name +
                  ' · ' +
                  r.body +
                  ' · ' +
                  r.age +
                  (r.place ? ' · Goal rank ' + r.place : '') +
                  (p.valid
                    ? ' · ' +
                      r.matches.length +
                      ' match · ' +
                      (r.talents.length - r.matches.length) +
                      ' off goal · ' +
                      (5 - r.talents.length) +
                      ' open'
                    : '')
                }
                style={{ '--i': Math.min(i, 10) }}
                disabled={p.scan}
                onClick={() => {
                  offset.current = gallery.current.scrollTop
                  send('pet', r.id)
                }}
              >
                <Portrait src={photos[r.id]} />
                <b>{r.name}</b>
                {p.valid && <Dots pet={r} />}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="footer">
        {p.message && !p.scanResult ? (
          <small>{p.message}</small>
        ) : p.autoMessage ? (
          <small role="status">{p.autoMessage}</small>
        ) : !p.collection.length ? (
          <span />
        ) : p.valid ? (
          <div className="legend">
            <i className="dot success" />
            Match
            <i className="dot error" />
            Off goal
            <i className="dot blank" />
            Open
          </div>
        ) : (
          <small>Choose a goal to compare talents.</small>
        )}
        <button
          className="primary"
          disabled={!!p.error}
          onClick={() => send(p.scan ? 'scanStop' : 'scan')}
          aria-description="Opens Pets and selects Talents. Leave the keyboard and mouse free. F8 stops the scan."
        >
          <ScanLine size={16} />
          {p.scan ? 'Stop · F8' : p.scanResult?.level === 'error' ? 'Retry scan' : 'Scan collection'}
        </button>
      </div>
    </>
  )
}

function Choice({ initial, options, label, id, effects = {}, result }) {
  const [value, set] = useState(initial),
    [open, toggle] = useState(false),
    [focus, highlight] = useState(0)
  const box = useRef()
  const list = options.includes(value)
    ? options
    : options.filter((item) => item.toLowerCase().includes(value.trim().toLowerCase()))
  const update = (v) => {
    set(v)
    highlight(0)
    send('edit', [id, v])
  }
  const pick = (v) => {
    update(v)
    toggle(false)
    box.current.blur()
  }
  useEffect(() => {
    if (open)
      box.current.parentElement
        .querySelector('[aria-selected=true]')
        ?.scrollIntoView({ block: 'nearest' })
  }, [open, focus])
  const src = icons[effects[value]]
  return (
    <div
      className="choice"
      aria-description={open ? undefined : [value, result].filter(Boolean).join(' · ')}
    >
      {src && <img src={src} alt="" />}
      <input
        id={'choice' + id}
        aria-label={label}
        role="combobox"
        aria-expanded={open}
        aria-controls={'list' + id}
        placeholder={label}
        value={value}
        maxLength="60"
        ref={box}
        onChange={(e) => {
          update(e.target.value)
          toggle(true)
        }}
        onFocus={(e) => {
          e.target.select()
          highlight(Math.max(0, list.indexOf(value)))
          toggle(true)
        }}
        onClick={() => toggle(true)}
        onBlur={() => toggle(false)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') toggle(false)
          if (e.key === 'Enter' && open && list[focus]) pick(list[focus])
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault()
            toggle(true)
            if (list.length)
              highlight((focus + list.length + (e.key === 'ArrowDown' ? 1 : -1)) % list.length)
          }
        }}
      />
      <ChevronDown size={14} />
      {result && (
        <label htmlFor={'choice' + id} className={result.includes(' · ') ? 'below' : ''}>
          {result.split(' · ')[0]}
        </label>
      )}
      {open && list.length > 0 && (
        <div className="menu suggestions" role="listbox" id={'list' + id}>
          {list.map((item, i) => (
            <button
              key={item}
              tabIndex={-1}
              role="option"
              aria-selected={i === focus}
              onMouseDown={(e) => {
                e.preventDefault()
                pick(item)
              }}
            >
              {icons[effects[item]] && <img src={icons[effects[item]]} alt="" />}
              {item}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

function Editor({ p }) {
  const { build: b } = p
  return (
    <>
      <div className="scroll">
        <div className="goalEditor">
          <div className="goalBasics">
            <label>
              Goal name
              <input
                maxLength="60"
                aria-label="Goal name"
                defaultValue={b.name}
                placeholder="Goal name"
                onChange={(e) => send('edit', [0, e.target.value])}
              />
            </label>
            <div className="label">
              Pet body
              <Choice id={1} label="Pet body" initial={b.body} options={p.bodies} />
            </div>
            <div className="caps">
              <div className="row">
                <h3>Base stats</h3>
                <button className="link" onClick={() => send('max')}>
                  Max all
                </button>
              </div>
              {p.stats.map((name, i) => (
                <label key={name}>
                  {icons[name] && <img src={icons[name]} alt="" />}
                  {name}
                  <input
                    type="number"
                    min={1}
                    max={p.max[i]}
                    defaultValue={b.caps[i]}
                    onBlur={(e) => {
                      e.target.value = Math.max(
                        1,
                        Math.min(p.max[i], Math.floor(Number(e.target.value))),
                      )
                      send('edit', [8 + i, e.target.value])
                    }}
                    onChange={(e) => send('edit', [8 + i, e.target.value])}
                  />
                </label>
              ))}
            </div>
          </div>
          <div className="talents">
            <h3>Talents</h3>
            {b.talents.map((t, i) => (
              <Choice
                key={i}
                id={i + 2}
                initial={t}
                label={'Talent ' + (i + 1)}
                options={p.talents}
                effects={p.effects}
                result={p.results[i]}
              />
            ))}
            <h3>Jewel</h3>
            <Choice
              id={7}
              initial={b.jewel}
              label="Optional jewel"
              options={p.talents}
              effects={p.effects}
              result={p.results[5]}
            />
          </div>
        </div>
      </div>
      <div className="footer goalSummary">
        <div className="grow">
          <b aria-description={p.total}>{p.total}</b>
          <small role="status">{p.note}</small>
        </div>
        {p.saved && (
          <button className="icon" aria-label="Delete goal" onClick={() => send('delete')}>
            <Trash2 size={17} />
          </button>
        )}
        <button className="primary" disabled={!p.canSave} onClick={() => send('save')}>
          Save goal
        </button>
      </div>
    </>
  )
}

function Guide({ p, photos, selected }) {
  const { heading, detail, pets, backups, trainingId, partnerId, checkId, eggId, kiosk } = p.guide
  const cooling = useHatchWait(p.hatchTimer)
  const allowance = trainingAllowance(p.energy)
  const byId = new Map(p.collection.map((pet) => [pet.id, pet]))
  const [pending, confirm] = useState(p.offerTraining ? trainingId : null)
  const choosing = trainingId && pending === trainingId && !p.scan
  const runs = p.energy?.pet?.runsNow ?? 0
  const canSkip = p.energy?.enabled && !p.energy.warning && runs > 0
  const start = (action, limit) => {
    confirm(null)
    send(action, limit ? { id: trainingId, runs: limit } : trainingId)
  }
  const price =
    partnerId &&
    `Auto-hatch a perfect Sparkling Elf match for ${p.guide.hatchGold.toLocaleString()} gold, plus up to ${p.guide.earlyLimit.toLocaleString()} to hatch early. Train a matching baby automatically within the energy budget.`
  const partner = partnerId && !cooling && (
    <button
      className={kiosk ? 'primary' : 'link'}
      aria-description={price}
      onClick={() => send('findPartner', partnerId)}
    >
      <Search size={15} /> Find Partner
    </button>
  )
  if (kiosk && cooling && !p.scan) {
    const parent = byId.get(pets[0])
    return (
      <div className="scroll">
        <div className="guide">
          <HatchClock timer={p.hatchTimer} />
          <button className="hatchParent" onClick={() => send('pet', parent.id)}>
            <Portrait src={photos[parent.id]} />
            <span>
              <small>Next hatch</small>
              <b>{parent.name}</b>
            </span>
          </button>
          {selected && (
            <button className="link" onClick={() => send('collectionPlan')}>
              <ArrowLeft size={15} /> {p.project ? 'Project plan' : 'Collection plan'}
            </button>
          )}
        </div>
      </div>
    )
  }
  return (
    <div className="scroll">
      <div className="guide" key={heading + p.original}>
        <div className="portraits">
          {pets.length ? (
            pets.map((id) => {
              const pet = byId.get(id)
              return (
                <button
                  className="pet"
                  key={id}
                  aria-label={'View ' + pet.name}
                  disabled={p.scan}
                  onClick={() => send('pet', id)}
                >
                  <Portrait src={photos[id]} />
                  <small>{pet.age}</small>
                  <Dots pet={pet} />
                </button>
              )
            })
          ) : eggId ? (
            <Egg size={52} className="warning" />
          ) : (
            <PawPrint size={44} />
          )}
        </div>
        <h2>{heading}</h2>
        {!(kiosk && partnerId) && <p>{detail}</p>}
        {trainingId && <TrainingEstimate e={p.energy} />}
        {cooling && <HatchClock compact timer={p.hatchTimer} />}
        {p.scan ? (
          <button className="primary" onClick={() => send('scanStop')}>
            <CircleStop size={15} /> Stop · F8
          </button>
        ) : choosing ? (
          <>
            <div className="cluster">
              <button className="link" onClick={() => confirm(null)}>
                Back
              </button>
              {canSkip && runs > 1 && (
                <button className="secondary" onClick={() => start('trainBatch', 1)}>
                  Train once · {p.guide.skipCost} energy
                </button>
              )}
              {canSkip && (
                <button className="primary" onClick={() => start('trainBatch', runs)}>
                  <Play size={15} /> {runs > 1 ? 'Train up to ' + runs : 'Train once'} ·{' '}
                  {p.energy.pet.spendNow} energy
                </button>
              )}
            </div>
            <small className="trainingPreview">
              {canSkip
                ? p.guide.retryNote
                : p.energy?.warning || 'No runs available. Check energy and garden reserve.'}
            </small>
            <details className="guideOptions">
              <summary>
                Other options <ChevronDown size={14} />
              </summary>
              <div className="cluster">
                <button className="link" onClick={() => start('train')}>
                  Preview only
                </button>
                <button className="link" disabled={!canSkip} onClick={() => start('skipOnce')}>
                  Skip only · {p.guide.skipCost} energy
                </button>
              </div>
              <small>Preview stops before spending energy. Skip stops before feeding.</small>
              {allowance && (
                <small>
                  {allowance.balance} · {allowance.spend}
                </small>
              )}
            </details>
          </>
        ) : (
          <>
            <div className="cluster">
              {selected && (
                <button className="link" onClick={() => send('collectionPlan')}>
                  <ArrowLeft size={15} /> {p.project ? 'Project plan' : 'Collection plan'}
                </button>
              )}
              {trainingId ? (
                <button className="primary" onClick={() => confirm(trainingId)}>
                  <Play size={15} /> Train {byId.get(pets[0]).name}
                </button>
              ) : kiosk && partnerId ? (
                partner
              ) : (
                (checkId || eggId || p.button !== 'View pet' || !pets.length) && (
                  <button
                    className="primary"
                    onClick={() =>
                      eggId
                        ? send('hatchEgg', eggId)
                        : checkId
                          ? send('checkTalents', checkId)
                          : send('guide')
                    }
                  >
                    {p.button}
                  </button>
                )
              )}
            </div>
            {kiosk && partnerId && <small className="trainingPreview">{price}</small>}
            {(backups.length > 0 || (!kiosk && partner)) && (
              <details className="guideOptions">
                <summary>
                  Breeding options <ChevronDown size={14} />
                </summary>
                {backups.length > 0 && (
                  <div className="backups">
                    <h3>
                      <ShieldCheck size={16} /> Keep as backup
                    </h3>
                    {backups.map((id) => {
                      const pet = byId.get(id)
                      return (
                        <button key={id} className="link" onClick={() => send('pet', id)}>
                          <b className="grow">{pet.name}</b>
                          <small>{pet.age}</small>
                          <Dots pet={pet} />
                        </button>
                      )
                    })}
                  </div>
                )}
                {!kiosk && partner && (
                  <>
                    {partner}
                    <small>{price}</small>
                  </>
                )}
              </details>
            )}
          </>
        )}
        {p.partners && (
          <div className="partnerResults" role="status">
            <small>
              Sparkling Elf · {p.partners.checked} checked · {p.partners.end}
              {p.partners.skipped > 0 && ` · ${p.partners.skipped} unreadable`}
            </small>
            {p.partners.top.map((candidate, i) => (
              <div key={i} aria-description={candidate.talents.join(' · ')}>
                <small>{i + 1}</small>
                <b className="grow">{candidate.name}</b>
                <small>{candidate.matches}/5</small>
                <span className={candidate.verdict === 'Good hatch' ? 'success' : 'warning'}>
                  {candidate.verdict}
                </span>
              </div>
            ))}
            <small>
              {p.partners.top[0].reason} ·{' '}
              {p.partners.hatchGold
                ? p.partners.eggStatus ||
                  `Hatch submitted for ${p.partners.hatchGold.toLocaleString()} gold`
                : 'No hatch made'}
            </small>
          </div>
        )}
      </div>
    </div>
  )
}

export function Pets({ data, photos }) {
  const p = data.pets,
    selected = p.collection?.find((r) => r.selected)
  return (
    <>
      <Section name="Pets" back={p.tab === 'Collection' && selected ? () => send('back') : null}>
        {p.tab === 'Goal' && <small>{data.status[0]}</small>}
        {p.tab === 'Collection' && !p.scan && (
          <label
            className="legend"
            aria-description="While Wizard101 is focused, pause on Talents to update a pet or compare a kiosk pair against saved goals."
          >
            Auto-update
            <button
              className="switch"
              role="switch"
              aria-label="Auto-update visible pets"
              aria-checked={p.autoUpdate}
              onClick={() => send('petAuto', !p.autoUpdate)}
            >
              <i />
            </button>
          </label>
        )}
        {!p.scan && (
          <Dropdown
            label={p.build.name || 'New goal'}
            options={p.goals}
            choose={(i) => send('goal', i)}
            extra={() => send('new')}
          />
        )}
      </Section>
      <Tabs
        items={p.tabs}
        label={(tab) => (tab === 'Goal' ? 'Goals' : tab)}
        value={p.tab}
        change={(tab) => send('tab', tab)}
      />
      {p.trainResult?.level === 'error' && <ScanResult result={p.trainResult} />}
      {p.searchResult && !p.partners && <ScanResult result={p.searchResult} />}
      {p.guide?.eggId && p.scanResult && !p.scan && !p.searchResult && (
        <ScanResult result={p.scanResult} />
      )}
      <div className="tabContent enter" key={p.tab}>
        {p.tab === 'Collection' ? (
          <Collection p={p} photos={photos} />
        ) : p.tab === 'Family tree' ? (
          <FamilyTree
            key={p.original + ':' + p.family.records.length}
            p={p}
            photos={photos}
            Portrait={Portrait}
          />
        ) : p.tab === 'Goal' ? (
          <Editor key={data.revision} p={p} />
        ) : (
          <Guide p={p} photos={photos} selected={selected} />
        )}
      </div>
    </>
  )
}
