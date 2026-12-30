import React, { useState } from 'react'
import { ChevronDown, ChevronRight, Check, WandSparkles } from 'lucide-react'
import { Countdown } from './ui'
import { EnergyOrb } from './energy'
import './wizard.css'

function Portrait({ wizard }) {
  return (
    <span className="wizardPortrait" aria-hidden="true">
      {wizard?.portrait ? <img src={wizard.portrait} alt="" /> : <WandSparkles size={28} />}
      {wizard?.badge && <img className="schoolSeal" src={wizard.badge} alt="" />}
    </span>
  )
}

export function Wizard({ profiles, choose, review, energy, open, mobile }) {
  const [expanded, expand] = useState(false)
  const { active, wizards, detected, status, canSwitch } = profiles
  const other = detected && detected !== active
  const liveLabel = status === 'selection' ? 'Character select' : 'In game'
  const wizard = wizards.find((item) => item.id === active)
  const picker = choose && canSwitch && wizards.length > 1
  const state = other
    ? 'Viewing saved profile'
    : {
        saved: 'Saved',
        playing: 'In game',
        selection: 'Selected',
        unconfirmed: 'Open C to sync',
      }[status]
  const name = wizard?.name || 'Wizard profile'
  return (
    <div className="wizard">
      <Portrait wizard={wizard} />
      <div className="wizardInfo">
        {picker && mobile ? (
          <label className="wizardName wizardSelect">
            <span>{name}</span>
            <ChevronDown size={16} />
            <select
              aria-label="Switch wizard profile"
              value={active}
              onChange={(e) => choose(e.target.value)}
            >
              {wizards.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name} ({item.school}, level {item.level})
                  {item.id === detected ? ' - ' + liveLabel : ''}
                </option>
              ))}
            </select>
          </label>
        ) : picker ? (
          <div
            className="wizardPicker"
            onBlur={(e) => {
              if (!e.currentTarget.contains(e.relatedTarget)) expand(false)
            }}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                e.stopPropagation()
                expand(false)
                e.currentTarget.querySelector('button').focus()
              }
            }}
          >
            <button
              className="wizardName"
              aria-expanded={expanded}
              aria-label={'Switch saved wizard, ' + name}
              onClick={() => expand(!expanded)}
            >
              <span>{name}</span>
              <ChevronDown size={16} />
            </button>
            {expanded && (
              <div className="menu wizardList">
                {wizards.map((item) => (
                  <button
                    key={item.id}
                    onClick={() => {
                      expand(false)
                      choose(item.id)
                    }}
                  >
                    <Portrait wizard={item} />
                    <span>
                      {item.name}
                      <small>
                        {item.id === detected && liveLabel + ' / '}Level {item.level} · {item.school}
                      </small>
                    </span>
                    {item.id === active && <Check size={16} />}
                  </button>
                ))}
                {!mobile && review && (
                  <button
                    className="wizardReview"
                    onClick={() => {
                      expand(false)
                      review(active)
                    }}
                  >
                    Review deletion of {name}...
                  </button>
                )}
              </div>
            )}
          </div>
        ) : (
          <div className="wizardName">
            <span>{name}</span>
          </div>
        )}
        <div className="wizardDetails">
          {wizard ? (
            <>
              Level {wizard.level} · {wizard.school}{' '}
              <span data-state={other ? 'saved' : status}>{state}</span>
            </>
          ) : (
            'Open C in Wizard101 to sync'
          )}
        </div>
        <button className="wizardEnergy" onClick={open} aria-label="Energy planner">
          <EnergyOrb e={energy} mini />
          {energy.current == null ? (
            '—'
          ) : (
            <strong>
              {energy.current}
              {energy.cap ? ' / ' + energy.cap : ''}
            </strong>
          )}
          <span>
            {energy.warning ? (
              'Check settings'
            ) : !energy.enabled ? (
              'Paused'
            ) : energy.nextAt ? (
              <>
                +1 in <Countdown compact end={energy.nextAt} />
              </>
            ) : (
              'Energy'
            )}
          </span>
          <ChevronRight size={13} />
        </button>
      </div>
    </div>
  )
}
