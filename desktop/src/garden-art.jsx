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

function Sprout({ stage, needsCare }) {
  const tall = stage === 'Young' || stage === 'Mature' || stage === 'Elder'
  const full = stage === 'Mature' || stage === 'Elder'
  return (
    <g strokeLinejoin="round" strokeLinecap="round">
      <g transform={tall ? 'translate(0 -10)' : undefined}>
        {full && (
          <>
            <Leaf x={91} y={73} angle={28} scale={1.04} flip={-1} shade />
            <Leaf x={97} y={76} angle={36} scale={1.03} shade />
          </>
        )}
        <g className="gardenLeaves">
          <path d="M94 90Q88 54 111 42M93 64L77 52" fill="none" stroke="#163e24" strokeWidth="8" />
          <path d="M94 90Q88 54 111 42M93 64L77 52" fill="none" stroke="#8fc538" strokeWidth="4.5" />
          <Leaf x={93} y={62} angle={9} scale={0.99} flip={-1} />
          <Leaf x={96} y={54} angle={-2} scale={1.03} />
          {tall && <Leaf x={89} y={48} angle={-32} scale={0.53} flip={-1} />}
          {full && <Flower x={95} y={53} size={1.1} />}
        </g>
      </g>
      {stage && (
        <g transform={tall ? 'translate(94 104) scale(1.14) translate(-94 -104)' : undefined}>
          <path
            d="M72 96C69 84 81 67 94 65C108 64 113 76 117 88C122 104 109 111 93 111C81 111 74 106 72 96Z"
            fill={stage === 'Seedling' ? 'url(#lime)' : 'url(#honey)'}
            stroke="#413216"
            strokeWidth="2"
          />
          <path d="M78 84Q82 72 94 70" stroke="#fffcc3" strokeWidth="3" opacity=".74" fill="none" />
          <path
            d={
              needsCare
                ? 'M84 89v3M104 89v3M90 99q4-5 8 0'
                : 'M81 91q3-6 7-1M100 90q4-5 7 1M89 96q5 6 10 0'
            }
            stroke="#503317"
            strokeWidth="2.4"
            fill="none"
          />
          <path d="M80 95h3M105 95h3" stroke="#ed8149" strokeWidth="3" opacity=".8" />
          {stage === 'Elder' && (
            <path
              d="M82 70L78 55L88 61L94 49L100 61L110 55L106 70Q94 65 82 70"
              fill="url(#honey)"
              stroke="#8d4911"
              strokeWidth="2"
            />
          )}
        </g>
      )}
    </g>
  )
}

export function GardenArt({ stage, percent, needsCare }) {
  const fraction = Math.max(0, Math.min(100, percent ?? 0))
  return (
    <svg className="gardenArt" viewBox="0 0 188 158" aria-hidden="true">
      <defs>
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
      <circle cx="94" cy="81" r="69" fill="#282d21" stroke="url(#gardenGold)" strokeWidth="2.4" />
      <circle cx="94" cy="81" r="60" fill="url(#glade)" stroke="url(#gardenGold)" strokeWidth="2.5" />
      <g clipPath="url(#gardenWindow)">
        <g fill="none" stroke="#fff0a0" opacity=".28">
          <circle cx="94" cy="81" r="53" strokeDasharray="1 5" />
          <ellipse cx="94" cy="81" rx="76" ry="22" transform="rotate(-23 94 81)" />
        </g>
        <path d="M31 93Q58 72 103 98Q141 75 158 95V140H31" fill="#154936" />
        <Sprout stage={stage} needsCare={needsCare} />
        <path
          d="M41 115Q73 102 94 107Q114 100 147 114V145H41"
          fill="#703814"
          stroke="#351e13"
          strokeWidth="2"
        />
        <path d="M47 116Q67 104 83 110L74 115L97 109L122 108L140 118L108 115L80 123Z" fill="#c57930" />
        {[1, -1].map((side) => (
          <g key={side} transform={`translate(94 0) scale(${side} 1) translate(-94 0)`}>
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
    </svg>
  )
}
