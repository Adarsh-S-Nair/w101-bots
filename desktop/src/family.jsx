import React, { useState } from 'react'
import { ArrowLeft, ArrowUp, GitFork, Plus, Store, X } from 'lucide-react'
import { send } from './bridge'
import { Dropdown, pad } from './ui'
import './family.css'

function today() {
  const now = new Date()
  return [now.getFullYear(), pad(now.getMonth() + 1), pad(now.getDate())].join('-')
}

function Picker({ title, options, value, choose }) {
  const label = options.find((item) => item.value === value)?.label
  return (
    <div className="label">
      {title}
      <Dropdown
        custom
        label={label || 'Choose a pet'}
        options={options.map((o) => o.label)}
        choose={(i) => choose(options[i].value)}
      />
    </div>
  )
}

function RecordHatch({ p, cancel }) {
  const { suggested, kiosk, linked, issue } = p.family
  const [first, setFirst] = useState(suggested[0])
  const [second, setSecond] = useState(suggested[1])
  const [child, setChild] = useState()
  const [day, setDay] = useState(today)
  const [cost, setCost] = useState('')
  const [name, setName] = useState('')
  const [body, setBody] = useState('')
  const [submitted, setSubmitted] = useState(false)
  const owned = p.collection.map((pet) => ({
    value: pet.id,
    label: pet.name + ' · ' + pet.body,
    age: pet.age,
  }))
  const adults = owned.filter((pet) => !['Baby', 'Teen'].includes(pet.age))
  const partners = [
    ...kiosk.map((pet) => ({ value: pet.ref, label: 'Kiosk · ' + pet.name + ' · ' + pet.body })),
    { value: 'new', label: 'New kiosk pet' },
    ...adults.filter((pet) => pet.value !== first),
  ]
  const children = owned
    .filter((pet) => !linked.includes(pet.value) && ![first, second].includes(pet.value))
    .sort((a, b) => b.value - a.value)
  const ready =
    day &&
    day <= today() &&
    first != null &&
    second != null &&
    children.some((pet) => pet.value === child) &&
    (second !== 'new' || (name.trim() && body.trim()))
  function save() {
    setSubmitted(true)
    send('recordHatch', {
      goal: p.build.name,
      first,
      second: second === 'new' ? { name: name.trim(), body: body.trim() } : second,
      child,
      day,
      gold: cost ? Number(cost) : null,
    })
  }
  return (
    <>
      <div className="scroll hatchForm enter">
        <h2>Record hatch</h2>
        <p>Link a scanned baby to its parents in {p.build.name}.</p>
        <div className="fields">
          <Picker
            title="First parent"
            options={adults}
            value={first}
            choose={(id) => {
              setFirst(id)
              if (id === second) setSecond(undefined)
              if (id === child) setChild(undefined)
            }}
          />
          <Picker
            title="Second parent"
            options={partners}
            value={second}
            choose={(id) => {
              setSecond(id)
              if (id === child) setChild(undefined)
            }}
          />
          {second === 'new' && (
            <>
              <label>
                Kiosk pet name
                <input value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
              </label>
              <label>
                Kiosk pet body
                <input value={body} maxLength={80} onChange={(e) => setBody(e.target.value)} />
              </label>
            </>
          )}
          <div className="hatchChild">
            <Picker title="Offspring" options={children} value={child} choose={setChild} />
          </div>
          <label>
            Hatch date
            <input type="date" value={day} max={today()} onChange={(e) => setDay(e.target.value)} />
          </label>
          <label>
            Gold · optional
            <input
              inputMode="numeric"
              placeholder="Unknown"
              maxLength={9}
              value={cost}
              onChange={(e) => setCost(e.target.value.replace(/[^0-9]/g, ''))}
            />
          </label>
        </div>
        {!children.length && <small>Scan the new pet in Collection first.</small>}
        {submitted && issue && (
          <p className="error" role="alert">
            {issue}
          </p>
        )}
      </div>
      <div className="footer">
        <button className="link" onClick={cancel}>
          <ArrowLeft size={15} />
          Cancel
        </button>
        <button className="primary" disabled={!ready} onClick={save}>
          Save hatch
        </button>
      </div>
    </>
  )
}

function Details({ pet, build, source, onParents }) {
  return (
    <div className="familyDetails enter" aria-live="polite">
      <div className="eyebrow">{source}</div>
      <h2>{pet.name}</h2>
      <small>
        {pet.body}
        {pet.age && ' · ' + pet.age}
      </small>
      {!!pet.caps.length && (
        <div className="familyCaps" aria-label="Stat caps">
          {pet.caps.map((cap, i) => (
            <div key={i}>
              <small>{['STR', 'INT', 'AGI', 'WILL', 'PWR'][i]}</small>
              <b>{cap}</b>
            </div>
          ))}
        </div>
      )}
      <div className="row">
        <h3>{pet.pool.length ? 'Talent pool' : 'Talents'}</h3>
        {onParents && (
          <button className="link" onClick={onParents}>
            <ArrowUp size={13} />
            View hatch
          </button>
        )}
      </div>
      {!pet.pool.length && !pet.talents.length && <small>No talent information recorded.</small>}
      {(pet.pool.length ? pet.pool : pet.talents).map((t, i) => {
        const known = pet.talents.includes(t)
        const match = build.talents.includes(t)
        const jewel = build.jewel === t
        return (
          <div className="familySlot" key={i}>
            <small>{pad(i + 1)}</small>
            <span className={known ? '' : 'muted'}>{t}</span>
            {known && (
              <small className={match ? 'success' : jewel ? 'warning' : 'error'}>
                {match ? 'Match' : jewel ? 'Jewel goal' : 'Off goal'}
              </small>
            )}
          </div>
        )
      })}
    </div>
  )
}

export function FamilyTree({ p, photos, Portrait }) {
  const { records, error, canRecord } = p.family
  const [active, setActive] = useState(records.length - 1)
  const [selection, setSelection] = useState(null)
  const [editing, setEditing] = useState(false)
  const hatch = records[active]
  const findHatch = (pet) => records.findIndex((h) => h.child.ref === pet.ref)
  const selectHatch = (i) => {
    setActive(i)
    setSelection(null)
  }
  const hasAdults = p.collection.some((p) => !['Baby', 'Teen'].includes(p.age))
  if (error || (!hatch && (!canRecord || !hasAdults)))
    return (
      <div className="empty">
        <GitFork size={32} />
        {error ||
          p.error ||
          (!canRecord
            ? 'Save a goal to start its family tree.'
            : 'Scan your collection to find parents.')}
        {!error && (
          <button className="primary" onClick={() => send('tab', canRecord ? 'Collection' : 'Goal')}>
            {canRecord ? 'Collection' : 'Goals'}
          </button>
        )}
      </div>
    )
  if (editing) return <RecordHatch p={p} cancel={() => setEditing(false)} />
  const add = canRecord && hasAdults && (
    <button className="link" onClick={() => setEditing(true)}>
      <Plus size={15} />
      Record hatch
    </button>
  )
  if (!hatch)
    return (
      <div className="empty">
        <GitFork size={32} />
        <h3>No hatches for {p.build.name}</h3>
        {add}
      </div>
    )

  // Show two generations at a time. Follow either parent to go back further.
  const sides = [hatch.first, hatch.second]
  const branch = sides.findIndex((pet) => findHatch(pet) >= 0)
  const previous = branch >= 0 ? records[findHatch(sides[branch])] : null
  const picked = selection?.pet || hatch.child
  const child = p.collection.find((p) => p.id === hatch.child.photo)
  const live = !selection && child
  const uses = records.filter((h) => h.second.ref === picked.ref).length
  const source = picked.kiosk
    ? 'Kiosk · ' + uses + (uses === 1 ? ' hatch' : ' hatches')
    : live
      ? 'Collection'
      : 'Saved at recording'
  const shown = selection?.record || hatch
  const parentIndex = findHatch(picked)
  function node(pet, record) {
    const current = !record && child ? child : pet
    return (
      <button
        className="pet familyNode"
        aria-pressed={picked.ref === pet.ref}
        aria-label={pet.name + (pet.kiosk ? ' · Kiosk' : '')}
        data-tip={pet.name}
        onClick={() => setSelection(record ? { pet, record } : null)}
      >
        <Portrait src={photos[pet.photo]} />
        <b>{pet.name}</b>
        {pet.kiosk ? (
          <small className="warning">
            <Store size={12} />
            Kiosk
          </small>
        ) : (
          <small>{current.age}</small>
        )}
      </button>
    )
  }
  function pair(h) {
    return (
      <div className="familyPair">
        {node(h.first, h)}
        <X size={14} />
        {node(h.second, h)}
      </div>
    )
  }
  return (
    <>
      <div className="row familyBar">
        <Dropdown
          label={hatch.child.name}
          options={records.map((r) => r.child.name)}
          choose={selectHatch}
        />
        {add}
      </div>
      <div className="scroll">
        <div className="familyLayout enter" key={active}>
          <div className="lineage">
            {previous && (
              <>
                {pair(previous)}
                <div className={'branch ' + (branch === 1 ? 'right' : '')} />
              </>
            )}
            {pair(hatch)}
            <div className="branch direct" />
            {node(hatch.child)}
          </div>
          <Details
            key={picked.ref}
            pet={live || picked}
            build={p.build}
            source={source}
            onParents={
              parentIndex >= 0 && parentIndex !== active ? () => selectHatch(parentIndex) : null
            }
          />
        </div>
      </div>
      <div className="footer familyFooter">
        <small>
          {shown.child.name} ·{' '}
          {new Date(shown.day + 'T12:00:00').toLocaleDateString(undefined, {
            month: 'short',
            day: 'numeric',
            year: 'numeric',
          })}
          {shown.gold != null && ' · ' + shown.gold.toLocaleString() + ' gold'}
          {shown.screenshot && ' · Kiosk listing'}
        </small>
        <button className="link" onClick={() => send('tab', 'Guide')}>
          View guide
        </button>
      </div>
    </>
  )
}
