import React from 'react'
import { Check, LockKeyhole, Sparkles, X } from 'lucide-react'
import { icons, send } from './bridge'
import { HatchClock } from './hatch'
import { TrainingEstimate } from './energy'
import './guide.css'

const stages = ['Teen', 'Adult', 'Ancient', 'Epic', 'Mega']

export function Talent({ p, pet, name }) {
  const { effect, rarity } = p.talentInfo[name] || {}
  const dots = p.rarities.indexOf(rarity)
  const match = pet.matches.some((t) => t.toLowerCase() === name.toLowerCase())
  const verdict = p.valid ? (match ? 'Matches goal' : 'Outside goal') : ''
  const Mark = match ? Check : X
  return (
    <div
      className="talentRibbon"
      aria-description={[name, effect, rarity || 'Unknown rarity', verdict].filter(Boolean).join(' · ')}
    >
      {p.valid && (
        <Mark className={match ? 'hit' : 'miss'} size={14} strokeWidth={3} aria-label={verdict} />
      )}
      <b>{name}</b>
      {dots >= 0 && (
        <span className="rarityPips" role="img" aria-label={rarity}>
          {Array.from({ length: dots }, (_, i) => (
            <i key={i} />
          ))}
        </span>
      )}
      <span className="talentSeal" data-effect={effect}>
        {icons[effect] ? <img src={icons[effect]} alt={effect} /> : <Sparkles size={18} />}
      </span>
    </div>
  )
}

function TalentList({ p, pet }) {
  return (
    <section className="talentList">
      <div>
        <h3>Talents</h3>
        <small>{pet.talents.length} / 5</small>
      </div>
      {pet.talents.map((name) => (
        <Talent key={name} p={p} pet={pet} name={name} />
      ))}
      {stages.slice(pet.talents.length).map((age) => (
        <div key={age} className="lockedTalent">
          <LockKeyhole size={13} /> Reveals at {age}
        </div>
      ))}
    </section>
  )
}

function Experience({ plan }) {
  const percent = Math.min(100, (plan.xp / plan.total) * 100)
  return (
    <div className="guideXP">
      <div>
        <b>
          {plan.age} → {plan.nextStage}
        </b>
        <small>
          {plan.xp.toLocaleString()} / {plan.total.toLocaleString()} XP
        </small>
      </div>
      <div
        role="progressbar"
        aria-label={'XP to ' + plan.nextStage}
        aria-valuenow={plan.xp}
        aria-valuemax={plan.total}
      >
        <i style={{ width: percent + '%' }} />
      </div>
    </div>
  )
}

export function GuideSheet({ p, pets, photos, Portrait, cooling, ready, choosing, children }) {
  const { heading, detail, kiosk, partnerId, trainingId } = p.guide
  const pet = pets.length === 1 && pets[0]
  const plan = trainingId && p.energy?.pet
  const waiting = kiosk && cooling && !p.scan
  const showDetail = !waiting && !(kiosk && partnerId)
  return (
    <>
      <header className="guideHeader">
        {pets.map((item) => (
          <button
            className="pet"
            key={item.id}
            aria-label={'View ' + item.name}
            disabled={p.scan}
            onClick={() => send('pet', item.id)}
          >
            <Portrait src={photos[item.id]} />
          </button>
        ))}
        <div className="grow">
          <h2>{plan ? plan.name : heading}</h2>
          {pet && <small>{[pet.body, !plan && pet.age].filter(Boolean).join(' · ')}</small>}
          {plan && <Experience plan={plan} />}
          {!pet && <p>{detail}</p>}
        </div>
        {cooling && !waiting && <HatchClock compact timer={p.hatchTimer} />}
      </header>
      <div className="guideColumns">
        {pet && <TalentList p={p} pet={pet} />}
        <section className="guidePlan">
          {waiting && <HatchClock timer={p.hatchTimer} />}
          {trainingId && !choosing && (
            <TrainingEstimate e={p.energy} warning={p.trainingWarning} ready={ready} />
          )}
          {!choosing && pet && showDetail && detail && <p>{detail}</p>}
          {children}
        </section>
      </div>
    </>
  )
}
