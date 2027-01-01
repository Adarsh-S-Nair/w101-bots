import React from 'react'
import { Medallion } from './currency'
import { Spark } from './ui'

export function ExitDoor() {
  return (
    <svg viewBox="0 0 64 64" aria-hidden="true">
      <defs>
        <linearGradient id="exitBrass" x2="0.25" y2="1">
          <stop stopColor="#fff6ac" />
          <stop offset=".44" stopColor="#f3ac39" />
          <stop offset=".8" stopColor="#ae5414" />
          <stop offset="1" stopColor="#ffce55" />
        </linearGradient>
      </defs>
      <g stroke="#452017" strokeWidth="2.5" strokeLinejoin="round">
        <path d="M7 55V26a21 21 0 0 1 42 0v29Z" fill="url(#exitBrass)" />
        <path d="M13 53V26a15 15 0 0 1 30 0v27Z" fill="#251655" />
        <path d="M13 26Q13 14 29 11V60L13 54Z" fill="#8f4dbe" />
        <path d="M17 25Q17 19 25 16V54L17 51Z" fill="#542387" stroke="#e59836" strokeWidth="1.6" />
        <circle cx="24" cy="37" r="3.1" fill="#ffdf60" strokeWidth="1.5" />
        <path d="M31 33H46L44 24L62 39L44 54L46 45H31Z" fill="#ffbe21" />
        <path d="M33 35H49L47 30L57 39H33Z" fill="#fff994" stroke="none" />
      </g>
      <Spark x={12} y={13} size={1.15} />
    </svg>
  )
}

function Book({ compact }) {
  return (
    <g stroke="#401c16" strokeWidth="2.6">
      <path d="M12 23Q23 21 32 27Q41 21 52 23V45Q41 44 34 49H30Q23 44 12 45Z" fill="#c12c30" />
      <path d="M15 19Q24 18 32 24Q40 18 49 19V40Q41 39 32 45Q23 39 15 40ZM32 24V45" />
      {!compact && (
        <path
          d="M20 26L27 28M20 31L27 33M20 36L25 37M37 28L44 26M37 33L44 31M37 38L42 36"
          stroke="#ab6127"
          strokeWidth="1.6"
        />
      )}
      <path
        d="M32 8L34 14L40 16L34 18L32 23L30 18L24 16L30 14Z"
        fill="#fff5a8"
        stroke="#8c500b"
        strokeWidth="1.4"
      />
    </g>
  )
}

function QuestScroll({ compact }) {
  return (
    <g stroke="#4c210e" strokeWidth="2.4" transform="rotate(9 32 32)">
      <path
        d="M18 14H48Q54 14 52 23H46V45Q46 51 40 51H15Q9 51 11 42H17V21Q14 16 18 14Z"
        fill="#ce762e"
      />
      <path d="M16 14H48Q43 15 44 23L46 45Q47 51 41 51H16Q21 50 18 42V22Q18 17 16 14Z" />
      <path d="M11 42H38Q36 49 42 51H16Q9 51 11 42Z" fill="#ffca62" />
      <path d="M27 22Q31 18 35 22L33 32H29Z" fill="#be2919" strokeWidth="1.8" />
      <circle cx="31" cy="37" r="2.6" fill="#be2919" strokeWidth="1.6" />
      {!compact && <path d="M20 17H40M15 46H33" stroke="#fff9d6" strokeWidth="1.6" />}
    </g>
  )
}

function Sprout({ compact }) {
  return (
    <g stroke="#113319" strokeWidth="3">
      <path d="M16 48Q31 35 48 48Q33 60 16 48Z" fill="#9c531b" stroke="#482b10" />
      <g className="sprout">
        <path d="M30 46Q30 32 38 23M31 41L22 32" fill="none" strokeWidth="6" />
        <path d="M30 46Q30 32 38 23M31 41L22 32" fill="none" stroke="#a4ee35" strokeWidth="3" />
        <path d="M33 32Q28 14 50 14Q50 33 33 32ZM29 39Q12 41 11 24Q30 23 29 39Z" />
        {!compact && <path d="M33 32L44 20M29 39L17 29" stroke="#398413" strokeWidth="2.3" />}
      </g>
      <g color="#ffffbb">
        <Spark x={22} y={17} size={0.86} delay={-1.4} />
      </g>
    </g>
  )
}

function Swords({ compact }) {
  const sword = (
    <g stroke="#241a35" strokeWidth="2.5">
      <path d="M28 39V16L32 7L36 16V39Z" />
      <path d="M32 13L34.5 17V37H32Z" fill="#7992be" stroke="none" />
      <path d="M29 41H35V53H29Z" fill="#9e4828" />
      <path d="M21 42L23 37Q32 35 41 37L43 42L34 40H30Z" fill="#ffcc47" />
      <circle cx="32" cy="53" r="3.6" fill="#ffd358" />
      {!compact && <circle cx="32" cy="38" r="2.6" fill="#ed4753" strokeWidth="1.5" />}
    </g>
  )
  return (
    <>
      <g transform="rotate(-43 32 32)">{sword}</g>
      <g transform="rotate(43 32 32)">{sword}</g>
    </>
  )
}

function Paw({ compact }) {
  return (
    <g stroke="#501739" strokeWidth="2.6">
      <ellipse cx="25" cy="20" rx="5.5" ry="7.5" transform="rotate(-12 25 20)" />
      <ellipse cx="39" cy="20" rx="5.5" ry="7.5" transform="rotate(12 39 20)" />
      <ellipse cx="15" cy="32" rx="5" ry="6.5" transform="rotate(-24 15 32)" />
      <ellipse cx="49" cy="32" rx="5" ry="6.5" transform="rotate(24 49 32)" />
      <path d="M32 28C26 28 25 34 21 38C14 46 20 53 28 50Q32 48 36 50C44 53 50 46 43 38C39 34 38 28 32 28Z" />
      {!compact && (
        <g color="#fffbe4">
          <Spark x={32} y={39} size={0.9} delay={-3.2} />
        </g>
      )}
    </g>
  )
}

export function EggBadge() {
  return (
    <Medallion
      className="eggBadge"
      enamel={['#8671f5', '#48339b', '#1f1147']}
      face={['#fffef4', '#ffe7ae', '#ed935a']}
    >
      <ellipse cx="32" cy="50" rx="15" ry="3.5" fill="#180e3d" />
      <path
        d="M32 10C24 10 16 26 16 36a16 16 0 0 0 32 0C48 26 40 10 32 10Z"
        stroke="#43203a"
        strokeWidth="2.6"
      />
      <g fill="#ac53bc">
        <ellipse cx="36" cy="23" rx="3.4" ry="4.7" transform="rotate(-25 36 23)" />
        <circle cx="26" cy="35" r="5.4" />
        <ellipse cx="40" cy="40" rx="3.5" ry="4.6" transform="rotate(28 40 40)" />
      </g>
      <path d="M23 26Q25 20 29 17" fill="none" stroke="white" strokeWidth="3.5" />
      <g color="#fff6a4">
        <Spark x={46} y={17} size={0.96} delay={-1.8} />
        <Spark x={13} y={32} size={0.62} />
      </g>
    </Medallion>
  )
}

function Cottage() {
  return (
    <g stroke="#472219" strokeWidth="3">
      <path d="M17 28L32 14L47 28V47H17Z" />
      <path d="M11 30L32 10L53 30L48 35L32 20L16 35Z" fill="#ef5334" />
      <path d="M26 47V37A6 6 0 0 1 38 37V47Z" fill="#773622" />
      <path d="M18 27L32 14" stroke="#ffb050" strokeWidth="2" />
    </g>
  )
}

function Helm() {
  return (
    <g stroke="#1a2033" strokeWidth="3">
      <path className="plume" d="M32 20Q30 4 15 19Q25 15 26 22Z" fill="#ff4845" stroke="#63122a" />
      <path d="M15 33A17 16 0 0 1 49 33V45L34 53V39L46 34H18L29 39V53L15 45Z" />
      <path d="M14 33H50M32 19V33" stroke="#724315" strokeWidth="5" />
      <path d="M14 32H50M32 18V32" stroke="#ffcb4e" strokeWidth="3" />
    </g>
  )
}

const parchment = ['#fffef1', '#ffe5a2', '#e9ad52']
const emblems = {
  Home: [Cottage, ['#aaeafa', '#1585aa', '#0a4163'], parchment],
  Trivia: [Book, ['#80cdff', '#3466bf', '#142557'], parchment],
  Questing: [QuestScroll, ['#ffcc79', '#c34727', '#65112a'], parchment],
  Gardening: [Sprout, ['#89faff', '#0ca7aa', '#064854'], ['#e4ff76', '#94e537', '#33a018']],
  Farming: [Swords, ['#be82ff', '#6835aa', '#33154f'], ['#ffffff', '#ebf9ff', '#a6c1ed']],
  Pets: [Paw, ['#ff94b1', '#b72859', '#5c123d'], ['#fff8d9', '#ffcd9f', '#fa827c']],
  Gear: [Helm, ['#f68445', '#ab3024', '#601817'], ['#f1ffff', '#b6cdea', '#5a779d']],
}

export function Emblem({ name, compact = false }) {
  const [Art, enamel, face] = emblems[name]
  return (
    <Medallion className="emblem" enamel={enamel} face={face}>
      <Art compact={compact} />
    </Medallion>
  )
}
