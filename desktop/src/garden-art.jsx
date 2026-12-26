import React from 'react'
import { Spark } from './ui'

// The open arc leaves room for the percentage at the foot of the garden.
const arc = 'M59 137 A66 66 0 1 1 129 137'

function Leaf({ x, y, angle, scale, flip = 1, shade = false }) {
  return (
    <g transform={`translate(${x} ${y}) rotate(${angle}) scale(${scale * flip} ${scale})`}>
      <path
        d="M0 0C-4-24 15-34 42-30C36-24 37-9 23-3Q13 2 0 0Z"
        fill={shade ? 'url(#fern)' : 'url(#lime)'}
        stroke="#183e22"
        strokeWidth="1.9"
      />
      <path d="M0 0Q13-16 39-29Q24-3 0 0" fill="#145820" opacity=".34" />
      <path
        d="M1-1Q12-16 34-26M11-11L12-20M20-17L29-17"
        stroke={shade ? '#95ed95' : '#e6fb7b'}
        strokeWidth="1.4"
        fill="none"
      />
      <path d="M2-10Q7-29 34-29Q13-26 2-10" fill="#fffec4" opacity=".72" />
    </g>
  )
}

function Flower({ x, y, size }) {
  return (
    <g transform={`translate(${x} ${y}) scale(${size})`}>
      {[0, 72, 144, 216, 288].map((angle) => (
        <ellipse key={angle} cy="-4" rx="2.8" ry="4" transform={`rotate(${angle})`} fill="#fff4bd" />
      ))}
      <circle r="3.2" fill="#ffad24" stroke="#9d5114" />
    </g>
  )
}

function Sprout({ young, needsCare }) {
  return (
    <g strokeLinejoin="round" strokeLinecap="round">
      <g transform={young ? undefined : 'translate(0 14)'}>
        <g className="gardenLeaves">
          <path d="M94 93Q87 66 106 52M94 68L76 57" fill="none" stroke="#163e24" strokeWidth="8" />
          <path d="M94 93Q87 66 106 52M94 68L76 57" fill="none" stroke="#8fc538" strokeWidth="4.5" />
          <Leaf x={94} y={66} angle={5} scale={young ? 1 : 0.84} flip={-1} />
          <Leaf x={96} y={59} angle={-2} scale={young ? 1 : 0.82} />
          {young && <Leaf x={92} y={48} angle={-25} scale={0.48} flip={-1} />}
        </g>
      </g>
      {young ? (
        <>
          <path
            d="M69 94C68 78 77 57 94 58C111 58 115 75 119 89C123 105 109 112 93 112C77 112 70 105 69 94Z"
            fill="url(#honey)"
            stroke="#413216"
            strokeWidth="2.5"
          />
          <path d="M76 80Q80 65 94 63" stroke="#fffcc3" strokeWidth="3" opacity=".74" fill="none" />
          <path
            d={
              needsCare
                ? 'M83 85v4M105 85v4M89 99q5-6 10 0'
                : 'M80 88q3-7 8-1M100 87q5-6 8 1M89 94q5 7 10 0'
            }
            stroke="#503317"
            strokeWidth="2.8"
            fill="none"
          />
          <path d="M79 93h4M105 93h4" stroke="#ed8149" strokeWidth="3" />
          <Flower x={107} y={57} size={1.05} />
        </>
      ) : (
        <path
          d="M68 109Q76 86 94 83Q113 86 120 109Z"
          fill="url(#lime)"
          stroke="#224b1b"
          strokeWidth="2.5"
        />
      )}
    </g>
  )
}

function Potato({ x, hat, elder, needsCare }) {
  const skin = elder ? 'url(#aquaPotato)' : 'url(#honey)'
  return (
    <g
      transform={`translate(${x} ${hat ? 47 : 41})`}
      stroke={elder ? '#085459' : '#43261c'}
      strokeWidth="2.3"
    >
      <path
        d="M-16 26C-18 11-13 0 1 1Q17 1 16 22C17 35 24 48 10 54Q-3 59-14 52C-22 46-16 33-16 26Z"
        fill={skin}
      />
      <path d="M-10 35l-1 1m5 4v1m-6 4v1" opacity=".35" />
      {hat ? (
        <g transform="rotate(-8)">
          <path d="M-16 8L-13-3Q-10-9 0-5Q13-9 14-2L16 9Z" fill={elder ? '#208b9c' : '#905126'} />
          <path d="M-15 3Q0 7 15 3L16 9H-16Z" fill={elder ? '#115673' : '#442237'} />
          <path d="M-23 6Q0 11 22 6Q20 16-3 14Q-24 13-23 6Z" fill={elder ? '#73f7ff' : '#c28345'} />
          <path d="M-10 0Q-9-4-4-2" fill="none" stroke="#ffedbe" opacity=".7" />
        </g>
      ) : (
        <g fill={elder ? '#61ffc9' : '#de4921'}>
          <path d="M-17 15Q-25 8-19 3Q-20-5-11-5Q-6-13 2-9Q11-12 15-5Q24-4 22 5Q25 13 16 14Q13 6 6 8Q1 13-6 10Q-12 9-17 15Z" />
          <path
            d="M-13 1Q-12-3-8-2M-4-4Q-2-7 3-5M10-3L14 0"
            stroke={elder ? '#eefff7' : '#ffa746'}
            fill="none"
          />
        </g>
      )}
      {[-3, 9].map((cx) => (
        <g key={cx}>
          <circle cx={cx} cy="21" r="5.5" fill="#fff9d9" strokeWidth={hat ? 1.4 : 2.5} />
          <circle cx={cx + 1.7} cy="21.5" r="2.3" fill="#2a1e23" stroke="none" />
        </g>
      ))}
      {hat && (
        <path
          d="M4 30Q0 24-6 29L-9 32Q-3 36 4 32Q9 35 15 31Q9 24 4 30Z"
          fill={elder ? '#144466' : '#572d21'}
        />
      )}
      <path
        d={needsCare ? 'M0 38Q5 32 10 38' : hat ? 'M1 36Q5 39 9 35' : 'M0 30Q6 36 11 29'}
        fill="none"
      />
    </g>
  )
}

function Couch({ elder, needsCare, compact }) {
  const fabric = elder ? 'url(#aquaSeat)' : 'url(#blueSeat)'
  return (
    <g
      stroke={elder ? '#06394c' : '#192148'}
      strokeLinejoin="round"
      strokeLinecap="round"
      strokeWidth="2.6"
    >
      <path d="M47 90Q34 48 55 46Q93 37 134 46Q150 48 140 88Z" fill={fabric} />
      <path d="M52 85Q91 81 136 85L134 108Q94 115 56 108Z" fill={fabric} />
      <Potato x={108} elder={elder} needsCare={needsCare} />
      <Potato x={74} hat elder={elder} needsCare={needsCare} />
      <path
        d="M42 88C33 79 45 66 55 73Q62 76 61 88L64 106Q50 113 45 103Z
               M132 74C146 67 152 82 145 88L142 104Q136 112 124 106L126 87Q125 78 132 74Z"
        fill={fabric}
      />
      <path
        d="M45 81Q47 74 53 78M132 81Q136 74 141 79M71 106L113 106"
        fill="none"
        stroke="#c2fbff"
        opacity=".7"
      />
      {!compact && (
        <g transform="translate(104 82) rotate(-4)" strokeWidth="2">
          <path d="M17 3L8-7M17 3L26-9" fill="none" />
          <path d="M0 3L8 0H34V22L26 27H0Z" fill={elder ? '#246983' : '#773821'} />
          <rect y="3" width="28" height="24" rx="3" fill={elder ? '#3db7ba' : '#bd713a'} />
          <rect x="3" y="6" width="17" height="17" rx="4" fill="#234653" />
          <path d="M5 17V10Q5 8 9 8H16Z" fill="#76e7de" stroke="none" />
          <circle cx="24" cy="10" r="2" fill="#ffd778" strokeWidth="1.3" />
          <path d="M23 16h2M23 19h2" />
        </g>
      )}
      {elder && (
        <g color="#fffaca">
          <Spark x={55} y={48} size={1.45} />
          <Spark x={134} y={58} size={1.2} delay={-1.4} />
          <Spark x={92} y={88} size={0.95} delay={-2} />
          <Spark x={112} y={30} size={0.8} delay={-1} />
        </g>
      )}
    </g>
  )
}

// Only the current timer can project Elder. A visit still confirms the stage.
export function elderEstimated(stage, fraction) {
  return stage === 'Mature' && fraction >= 1
}

export function GardenArt({ stage, percent, needsCare, compact = false }) {
  const fraction = Math.max(0, Math.min(100, percent ?? 0))
  const seated = stage === 'Mature' || stage === 'Elder'
  const plant = seated ? (
    <Couch elder={stage === 'Elder'} needsCare={needsCare} compact={compact} />
  ) : stage === 'Seedling' || stage === 'Young' ? (
    <Sprout young={stage === 'Young'} needsCare={needsCare} />
  ) : null
  if (compact && !plant) return null
  return (
    <svg
      className={compact ? 'gardenMarker' : 'gardenArt'}
      viewBox={compact ? '36 23 116 94' : '0 0 188 158'}
      aria-hidden="true"
    >
      <defs>
        <linearGradient id="blueSeat" x2=".2" y2="1">
          <stop stopColor="#8ebefe" />
          <stop offset=".45" stopColor="#547bd3" />
          <stop offset="1" stopColor="#283779" />
        </linearGradient>
        <linearGradient id="aquaSeat" x2=".2" y2="1">
          <stop stopColor="#a0fff5" />
          <stop offset=".5" stopColor="#37dff2" />
          <stop offset="1" stopColor="#1685b6" />
        </linearGradient>
        <radialGradient id="aquaPotato" cx=".4" cy=".32" r=".75">
          <stop stopColor="#ecfff7" />
          <stop offset=".6" stopColor="#81ffeb" />
          <stop offset="1" stopColor="#00acc1" />
        </radialGradient>
        <radialGradient id="glade" cx=".5" cy=".6" r=".63">
          <stop stopColor="#8bd68b" />
          <stop offset=".52" stopColor="#176760" />
          <stop offset="1" stopColor="#071c29" />
        </radialGradient>
        <linearGradient id="gardenGold" x2="0" y2="1">
          <stop stopColor="#fff7aa" />
          <stop offset=".28" stopColor="#d28a2d" />
          <stop offset=".65" stopColor="#ffde72" />
          <stop offset="1" stopColor="#985721" />
        </linearGradient>
        <radialGradient id="lime" cx=".36" cy=".24" r=".83">
          <stop stopColor="#f9ff91" />
          <stop offset=".57" stopColor="#b4e637" />
          <stop offset="1" stopColor="#58a41c" />
        </radialGradient>
        <linearGradient id="fern" x2=".3" y2="1">
          <stop stopColor="#79d96b" />
          <stop offset="1" stopColor="#097156" />
        </linearGradient>
        <radialGradient id="honey" cx=".35" cy=".26" r=".76">
          <stop stopColor="#fff4a1" />
          <stop offset=".62" stopColor="#ffc054" />
          <stop offset="1" stopColor="#c36c25" />
        </radialGradient>
        <clipPath id="gardenWindow">
          <circle cx="94" cy="81" r="59" />
        </clipPath>
      </defs>
      {compact ? (
        plant
      ) : (
        <>
          <circle cx="94" cy="81" r="69" fill="#282d21" stroke="url(#gardenGold)" strokeWidth="2.4" />
          <circle
            cx="94"
            cy="81"
            r="60"
            fill="url(#glade)"
            stroke="url(#gardenGold)"
            strokeWidth="2.5"
          />
          <g clipPath="url(#gardenWindow)">
            <g fill="none" stroke="#fff0a0" opacity=".28">
              <circle cx="94" cy="81" r="53" strokeDasharray="1 5" />
              <ellipse cx="94" cy="81" rx="76" ry="22" transform="rotate(-23 94 81)" />
            </g>
            <path d="M31 93Q58 72 103 98Q141 75 158 95V140H31" fill="#154936" />
            {plant}
            <path
              d="M41 115Q73 102 94 107Q114 100 147 114V145H41"
              fill="#703814"
              stroke="#351e13"
              strokeWidth="2"
            />
            <path
              d="M47 116Q67 104 83 110L74 115L97 109L122 108L140 118L108 115L80 123Z"
              fill="#c57930"
            />
            {[1, -1].map((side) => (
              <g
                key={side}
                transform={`translate(94 0) scale(${side} 1) translate(-94 0) ${seated ? 'translate(23 48) scale(.56)' : ''}`}
              >
                <Leaf x={68} y={112} angle={28} scale={0.88} flip={-1} shade />
                <Leaf x={64} y={108} angle={-22} scale={0.65} flip={-1} />
                <Leaf x={72} y={119} angle={41} scale={0.63} flip={-1} />
                <Flower x={63} y={108} size={0.78} />
                <Flower x={74} y={114} size={0.49} />
              </g>
            ))}
          </g>
          <path d={arc} fill="none" stroke="#081910" strokeWidth="7" />
          {fraction > 0 && (
            <path
              d={arc}
              className="gardenArc"
              pathLength="100"
              fill="none"
              stroke="#aef565"
              strokeWidth="5"
              strokeLinecap="round"
              strokeDasharray={`${fraction} 100`}
            />
          )}
          <g color="#ffed91">
            {[
              [17, 68, 1.05],
              [45, 40, 0.6],
              [70, 28, 0.9],
              [118, 69, 0.68],
              [142, 82, 0.9],
              [166, 53, 0.74],
              [176, 88, 1.08],
              [55, 79, 0.63],
              [130, 18, 0.5],
              [26, 101, 0.5],
            ].map(([x, y, size], i) => (
              <Spark x={x} y={y} size={size} delay={i * -0.69} key={x} />
            ))}
          </g>
          <path d="M94 3L102 13L94 23L86 13Z" fill="#78f6bd" stroke="#955e17" strokeWidth="2" />
          <path d="M94 5V16L88 13Z" fill="#ebffcf" />
          {percent != null && (
            <g>
              <path
                d="M48 136L60 130Q94 122 128 130L140 136L128 143Q94 154 60 143Z"
                fill="#12322b"
                stroke="url(#gardenGold)"
                strokeWidth="2.5"
              />
              <text x="94" y="143" textAnchor="middle" fontSize="16" fontWeight="900" fill="#fff3b4">
                {Math.floor(fraction)}%
              </text>
            </g>
          )}
        </>
      )}
    </svg>
  )
}
