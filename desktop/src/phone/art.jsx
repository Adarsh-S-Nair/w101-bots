import React from 'react'
import { Spark } from '../ui'

function Spire({ x, y, s = 1, shade = false }) {
  return (
    <g transform={`translate(${x} ${y}) scale(${s})`}>
      <path d="M-11 0L-13 85H13L11 0Z" fill={shade ? '#382951' : 'url(#stone)'} stroke="#241833" />
      <path
        d="M-13 1Q-5-10 0-32Q3-14 14 1Q0-3-13 1Z"
        fill="url(#roof)"
        stroke="#25173b"
        strokeWidth="1.4"
      />
      <path d="M-12 2Q0-2 13 2M-9 8H11M-11 24H11" stroke="#b87958" strokeWidth="1.6" />
      <path d="M0-31V-47M0-45Q5-47 12-43L0-40" fill="#ff9760" stroke="#ffce78" strokeWidth=".8" />
      {[-5, 3].map((z) => (
        <path
          key={z}
          transform={'translate(' + z + ' 0)'}
          d="M0 19V14Q2 9 4 14V19Z M0 40V34Q2 29 4 34V40Z"
          fill="#ffdc88"
        />
      ))}
    </g>
  )
}
export function Skyline() {
  return (
    <svg aria-hidden="true" className="sky" viewBox="0 0 380 208" preserveAspectRatio="xMaxYMax slice">
      <defs>
        <linearGradient id="night" x2="0" y2="1">
          <stop stopColor="#231938" />
          <stop offset=".55" stopColor="#5a3f86" />
          <stop offset=".88" stopColor="#e1828c" />
          <stop offset="1" stopColor="#fcb680" />
        </linearGradient>
        <radialGradient id="haze">
          <stop stopColor="#ffe6bb" stopOpacity=".7" />
          <stop offset="1" stopColor="#fcacf6" stopOpacity="0" />
        </radialGradient>
        <linearGradient id="stone">
          <stop stopColor="#99718a" />
          <stop offset=".4" stopColor="#6e4b72" />
          <stop offset=".42" stopColor="#4e3966" />
          <stop offset="1" stopColor="#3b2754" />
        </linearGradient>
        <linearGradient id="roof">
          <stop stopColor="#957ed8" />
          <stop offset=".5" stopColor="#51338a" />
          <stop offset="1" stopColor="#241b45" />
        </linearGradient>
        <linearGradient id="fade">
          <stop stopColor="#23182f" />
          <stop offset=".43" stopColor="#241933" stopOpacity=".92" />
          <stop offset=".76" stopColor="#241933" stopOpacity="0" />
        </linearGradient>
        <linearGradient id="silk" x2="0" y2="1">
          <stop stopColor="#1e1728" stopOpacity="0" />
          <stop offset="1" stopColor="#1e1728" />
        </linearGradient>
      </defs>
      <path d="M0 0H380V208H0Z" fill="url(#night)" />
      <circle cx="295" cy="66" r="98" fill="url(#haze)" />
      <path d="M309 32A32 32 0 1 0 330 79A35 35 0 0 1 309 32" fill="#ffefb8" />
      <g fill="#ffecb3">
        {Array.from({ length: 79 }, (_, i) => (
          <circle
            key={i}
            cx={(i * 137.3) % 380}
            cy={(i * i * 5.7) % 128}
            r={0.44 + (i % 4) * 0.18}
            opacity={0.33 + (i % 6) * 0.1}
          />
        ))}
      </g>
      <g color="#fff1bb">
        {[
          [221, 39],
          [343, 25],
          [278, 21],
          [366, 71],
          [250, 72],
          [306, 58],
          [193, 84],
        ].map(([x, y], i) => (
          <Spark key={x} x={x} y={y} delay={-i} size={i % 2 ? 0.52 : 0.91} />
        ))}
      </g>
      <path
        d="M178 144Q207 132 233 146Q246 125 269 135L319 116L328 124L368 101L380 120V205H170Z"
        fill="#755280"
      />
      <path d="M123 118L179 103L243 150L272 139L313 160L380 119V208H110Z" fill="#513866" />
      <path d="M177 162Q215 143 261 167T380 148V208H160Z" fill="#3b2b53" />
      <Spire x={277} y={128} s={0.76} shade />
      <Spire x={350} y={125} s={0.72} shade />
      <Spire x={322} y={104} s={1.18} />
      <Spire x={300} y={123} s={0.9} />
      <path d="M285 163V136H333V163Z" fill="url(#stone)" />
      <path d="M280 138L295 122H326L341 138Z" fill="url(#roof)" stroke="#25163c" />
      <Spire x={335} y={140} s={0.83} />
      <Spire x={289} y={148} s={0.57} />
      <path d="M304 165V151Q309 141 314 151V165Z" fill="#ffd688" />
      <path d="M178 196L220 154L252 170L280 152L305 163L348 153L380 167V208H170Z" fill="#291d39" />
      <path d="M310 163Q352 168 307 179T322 207" stroke="#c08370" strokeWidth="2" fill="none" />
      <g fill="#201932">
        {[210, 220, 241, 255, 265, 369, 380, 360, 347].map((x, i) => (
          <path
            key={x}
            transform={`translate(${x} ${183 - (i % 3) * 6}) scale(${0.7 + (i % 4) * 0.27})`}
            d="M0-43L-7-25H-4L-10-15H-6L-13 0H13L6-15H10L4-25H7Z"
          />
        ))}
      </g>
      <path d="M0 0H380V208H0Z" fill="url(#fade)" />
      <path d="M0 147H380V208H0Z" fill="url(#silk)" />
    </svg>
  )
}
export function Sigil() {
  return (
    <svg viewBox="0 0 52 52" aria-hidden="true" className="sigil">
      <circle cx="26" cy="26" r="20" fill="#563080" stroke="#d69743" strokeWidth="2" />
      <circle cx="26" cy="26" r="16" fill="#332257" stroke="#eabd72" />
      <path
        d="M26 0L31 19L47 7L35 23L52 26L34 30L43 45L30 34L26 52L22 34L7 44L18 30L0 26L18 22L6 8L22 18Z"
        fill="#ffd886"
        stroke="#6c3621"
        strokeWidth="1"
      />
      <path d="M26 13L31 26L26 39L21 26Z" fill="#fffae4" />
    </svg>
  )
}
