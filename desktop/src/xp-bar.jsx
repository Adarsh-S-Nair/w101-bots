import React from 'react'

export function xpForecast(pet, available) {
  const percent = (100 * pet.xp) / pet.total
  const projected =
    available && pet.runsNow > 0 ? Math.min(pet.total, pet.xp + (pet.gainNow || 0)) : pet.xp
  const estimate = (100 * projected) / pet.total
  const preview = projected > pet.xp
  const hint = preview
    ? `Est. +${pet.gainNow.toLocaleString()} XP in ${pet.runsNow} ${pet.runsNow === 1 ? 'run' : 'runs'} · ${projected === pet.total ? 'Reaches ' + pet.nextStage : projected.toLocaleString() + ' / ' + pet.total.toLocaleString() + ' XP'}`
    : `${pet.total - pet.xp} XP to ${pet.nextStage}`
  return { pet, percent, estimate, preview, hint }
}

export function XPBar({ forecast }) {
  const { pet, percent, estimate, preview, hint } = forecast
  return (
    <div
      className="xpTrack"
      role="progressbar"
      aria-label={`${pet.name} XP to ${pet.nextStage}`}
      aria-valuenow={pet.xp}
      aria-valuetext={`${pet.xp} of ${pet.total} XP. ${hint}`}
      aria-description={hint}
      aria-valuemin={0}
      aria-valuemax={pet.total}
    >
      <i style={{ width: percent + '%' }} />
      {preview && <span className="xpForecast" style={{ width: estimate - percent + '%' }} />}
    </div>
  )
}
