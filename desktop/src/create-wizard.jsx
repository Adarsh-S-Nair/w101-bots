import React, { useEffect, useRef, useState } from 'react'
import { WandSparkles } from 'lucide-react'
import names from '../../assets/wizard-names.json'
import { send } from './bridge'

const schools = ['Ice', 'Fire', 'Storm', 'Life', 'Myth', 'Death', 'Balance']

export function NewWizard() {
  const dialog = useRef(null)
  const [open, setOpen] = useState(false)
  const [school, setSchool] = useState('Ice')
  const [style, setStyle] = useState('A')
  const [preset, setPreset] = useState('')
  const [parts, setParts] = useState(['', '', ''])
  const [submit, setSubmit] = useState(false)
  const random = parts.every((p) => !p)
  const choices = [names[style], names.prefix, names.suffix]
  const valid = random || parts.every((part, i) => choices[i].includes(part))

  function changeStyle(next) {
    setStyle(next)
    if (!names[next].includes(parts[0])) setParts(['', parts[1], parts[2]])
  }

  useEffect(() => {
    if (open) dialog.current.showModal()
  }, [open])

  function close() {
    dialog.current.close()
    setOpen(false)
    setSubmit(false)
  }

  function start() {
    if (!dialog.current.open || !valid) return
    close()
    send('createWizard', { school, style, preset: Number(preset), parts: random ? [] : parts, submit })
  }

  return (
    <>
      <button className="newWizard" aria-haspopup="dialog" onClick={() => setOpen(true)}>
        <WandSparkles size={17} aria-hidden="true" /> New wizard
      </button>
      <dialog
        ref={dialog}
        className="deleteDialog createDialog"
        aria-labelledby="createTitle"
        onCancel={close}
      >
        <header>
          <WandSparkles size={26} aria-hidden="true" />
          <h2 id="createTitle">New wizard</h2>
        </header>
        <p>
          Use a free slot on your current account. Start with the game closed or at character selection.
        </p>
        <div className="creationFields">
          <label>
            School
            <select value={school} onChange={(e) => setSchool(e.target.value)}>
              {schools.map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
          </label>
          <label>
            Style
            <select value={style} onChange={(e) => changeStyle(e.target.value)}>
              <option value="A">A / Boy</option>
              <option value="B">B / Girl</option>
            </select>
          </label>
          <label>
            Preset
            <input
              inputMode="numeric"
              maxLength={2}
              placeholder="Random"
              value={preset}
              onChange={(e) => setPreset(e.target.value.replace(/\D/g, '').replace(/^0/, ''))}
            />
          </label>
          {['First name', 'Prefix', 'Suffix'].map((label, i) => (
            <label key={label}>
              {label}
              <select
                value={parts[i]}
                onChange={(e) => setParts(parts.map((p, j) => (i === j ? e.target.value : p)))}
              >
                <option value="">{random ? 'Random' : 'Choose...'}</option>
                {choices[i].map((name) => (
                  <option key={name}>{name}</option>
                ))}
              </select>
            </label>
          ))}
        </div>
        <small aria-live="polite">
          {random
            ? 'Leave all three on Random for a game-picked name.'
            : valid
              ? parts[0] + ' ' + parts[1] + parts[2]
              : 'Choose all three name parts or clear all three.'}
        </small>
        <label className="creationConfirm">
          <input type="checkbox" checked={submit} onChange={(e) => setSubmit(e.target.checked)} />
          Press Done automatically after verifying the name
        </label>
        <div className="exitBar">
          <button onClick={close}>Cancel</button>
          <button className="primary" disabled={!valid} onClick={start}>
            {submit ? 'Create wizard' : 'Preview in game'}
          </button>
        </div>
      </dialog>
    </>
  )
}
