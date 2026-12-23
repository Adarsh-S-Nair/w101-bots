import React, { useState } from 'react'
import {
  ScanLine,
  Check,
  Shirt,
  Footprints,
  WandSparkles,
  Sword,
  Gem,
  CircleDot,
  PawPrint,
  BookOpen,
  Sparkles,
} from 'lucide-react'
import { Helmet, Section, date } from './ui'
import { send } from './bridge'
import './gear.css'

const slots = [
  ['Hat', Helmet],
  ['Robe', Shirt],
  ['Boots', Footprints],
  ['Wand', WandSparkles],
  ['Athame', Sword],
  ['Amulet', Gem],
  ['Ring', CircleDot],
  ['Pet', PawPrint],
  ['Deck', BookOpen],
]

function Sets({ gear }) {
  const [index, select] = useState(Math.max(0, gear.equipped - 1))
  const [rows, update] = useState(gear.sets)
  const current = rows[index]
  const valid = rows.every(({ name, items }) => name.trim() && items.every((item) => item.trim()))
  function field(label, value, position) {
    if (!gear.review) return <span aria-description={value}>{value}</span>
    return (
      <input
        aria-label={label}
        value={value}
        maxLength={80}
        spellCheck={false}
        onChange={(e) =>
          update(
            rows.map((row, i) =>
              i !== index
                ? row
                : position === undefined
                  ? { ...row, name: e.target.value }
                  : { ...row, items: row.items.map((v, j) => (j === position ? e.target.value : v)) },
            ),
          )
        }
      />
    )
  }
  return (
    <>
      <div className="gearLayout">
        <div className="gearList">
          {rows.map(({ name }, i) => (
            <button key={i} aria-pressed={i === index} onClick={() => select(i)}>
              <strong>{name || 'Unnamed set'}</strong>
              <small>
                Ctrl + {i + 1}
                {gear.equipped === i + 1 && <span className="success"> · Equipped</span>}
              </small>
            </button>
          ))}
        </div>
        <div className="gearDetails enter" key={index}>
          <h3>{field('Set name', current.name)}</h3>
          {slots.map(([label, Icon], i) => (
            <div key={label} className="gearItem">
              <div>
                <Icon size={15} aria-hidden />
                {label}
              </div>
              {field(label, current.items[i], i)}
            </div>
          ))}
        </div>
      </div>
      {gear.review ? (
        <div className="footer">
          <span className="muted">
            {valid ? 'Check names before replacing the local list.' : 'Enter a name for every field.'}
          </span>
          <button className="primary" disabled={!valid} onClick={() => send('gearSave', rows)}>
            <Check size={15} />
            Save locally
          </button>
        </div>
      ) : (
        <div className="footer muted">
          <span>Equipped status at last scan</span>
          <span>
            {date(gear.stamp * 1000, {
              month: 'short',
              day: 'numeric',
              hour: 'numeric',
              minute: '2-digit',
            })}
          </span>
        </div>
      )}
    </>
  )
}

export function Gear({ data }) {
  const { gear } = data
  const { review, scanning, sets, error } = gear
  return (
    <>
      <Section name="Gear">
        {scanning ? (
          <button className="link" onClick={() => send('gearStop')}>
            Stop scan
          </button>
        ) : review ? (
          <button className="link" onClick={() => send('gearDiscard')}>
            Discard scan
          </button>
        ) : (
          <button className="primary" onClick={() => send('gearScan')}>
            <ScanLine size={15} />
            Scan sets
          </button>
        )}
      </Section>
      {error && (
        <p className="warning" role="alert">
          {error}
        </p>
      )}
      {!scanning && sets.length ? (
        <Sets key={review ? 'review' : 'saved'} gear={gear} />
      ) : (
        <div className="empty gearEmpty">
          <div className="gearEmblem">
            <Helmet size={41} />
            <Sparkles size={16} />
          </div>
          <h2>{scanning ? 'Scanning equipment sets' : 'Equipment sets'}</h2>
          {scanning && sets.length > 0 && (
            <strong className="success">
              {sets.filter((set) => set.items.length).length} of {sets.length} sets read
            </strong>
          )}
          <div role="status">
            {scanning
              ? 'Return to Wizard101. ' + (gear.prompt || 'Open Backpack → Equipment Sets.')
              : 'Open Backpack → Equipment Sets in Wizard101. Start a scan, then hover over each set until the widget confirms it.'}
          </div>
          <small>Reads names and shortcuts without changing your gear.</small>
        </div>
      )}
    </>
  )
}
