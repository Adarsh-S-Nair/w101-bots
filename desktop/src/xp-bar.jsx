import React from 'react'

export function XPBar({ pet, hint }) {
  const percent = Math.min(100, (100 * pet.xp) / pet.total)
  return (
    <div
      className="xpTrack"
      role="progressbar"
      aria-label={`${pet.name} XP to ${pet.nextStage}`}
      aria-valuenow={pet.xp}
      aria-valuetext={`${pet.xp} of ${pet.total} XP${hint ? '. ' + hint : ''}`}
      aria-valuemin={0}
      aria-valuemax={pet.total}
    >
      <i style={{ width: percent + '%' }} />
    </div>
  )
}
