import React, { useState, useEffect, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import { pages, nav } from './ui'
import { Emblem } from './emblems'
import { Home, Trivia, Garden, Questing } from './pages'
import { Pets } from './pets'
import { Gear } from './gear'
import { backend, connect } from './bridge'
import './styles.css'

const screens = {
  home: Home,
  trivia: Trivia,
  gardening: Garden,
  questing: Questing,
  pets: Pets,
  gear: Gear,
}

function Navigation({ current, disabled }) {
  const [hovered, setHovered] = useState(null)
  const active = pages.findIndex((name) => name.toLowerCase() === current)
  const preview = disabled ? null : hovered
  return (
    <nav aria-label="Launcher" style={{ '--marker': preview ?? active }}>
      {pages.map((page, index) => (
        <button
          aria-current={index === active ? 'page' : undefined}
          aria-label={page}
          key={page}
          disabled={disabled}
          onPointerEnter={() => setHovered(index)}
          onPointerLeave={() => setHovered(null)}
          onClick={() => nav(page)}
        >
          <Emblem name={page} compact />
          <span aria-hidden>{page}</span>
        </button>
      ))}
    </nav>
  )
}

// Keep one tooltip outside scrolling and animated panels so it can't be clipped.
function Tooltip() {
  const ref = useRef(null)
  useEffect(() => {
    const tip = ref.current
    const selector = '[aria-description], [data-tip], .icon[aria-label], .backButton'
    let timer, anchor
    const hide = () => {
      clearTimeout(timer)
      anchor = null
      tip.hidden = true
    }
    const show = (event) => {
      const el = event.target.closest(selector)
      if (!el || el === anchor || event.pointerType === 'touch') return
      if (event.type === 'focusin' && !event.target.matches(':focus-visible')) return
      hide()
      anchor = el
      timer = setTimeout(() => {
        const text =
          el.dataset.tip ?? el.getAttribute('aria-description') ?? el.getAttribute('aria-label')
        if (!text || !el.isConnected) return
        tip.textContent = text
        tip.hidden = false
        const box = el.getBoundingClientRect()
        const x = box.left + (box.width - tip.offsetWidth) / 2
        const above = box.top - tip.offsetHeight - 8
        const top = document.querySelector('nav').getBoundingClientRect().top
        const y = above >= top + 8 ? above : box.bottom + 8
        tip.style.left = Math.max(8, Math.min(x, innerWidth - tip.offsetWidth - 8)) + 'px'
        tip.style.top = Math.max(8, Math.min(y, innerHeight - tip.offsetHeight - 8)) + 'px'
      }, 280)
    }
    const leave = (event) => {
      if (!anchor?.contains(event.relatedTarget)) hide()
    }
    const events = {
      pointerover: show,
      pointerout: leave,
      focusin: show,
      focusout: leave,
      pointerdown: hide,
      keydown: hide,
      scroll: hide,
      resize: hide,
      blur: hide,
    }
    for (const [type, fn] of Object.entries(events)) window.addEventListener(type, fn, true)
    return () => {
      hide()
      for (const [type, fn] of Object.entries(events)) window.removeEventListener(type, fn, true)
    }
  }, [])
  return <div ref={ref} className="tooltip" aria-hidden="true" hidden />
}

function App() {
  const [data, set] = useState(),
    [photos, savePhotos] = useState({})
  useEffect(() => {
    connect(set, savePhotos)
    // The embedded browser can consume the window's native reload shortcut.
    const reload = (event) => {
      if (event.ctrlKey && event.key.toLowerCase() === 'r') {
        event.preventDefault()
        if (!event.repeat) backend?.command('reload', 'null')
      }
    }
    window.addEventListener('keydown', reload)
    return () => window.removeEventListener('keydown', reload)
  }, [])
  useEffect(() => {
    if (data) backend.rendered()
  }, [!!data])
  if (!data) return null
  const View = screens[data.page]
  return (
    <div className={'app ' + data.theme}>
      <Navigation current={data.page} disabled={data.pets?.scan} />
      <main key={data.page + (data.wizardId || '')} className="enter">
        {data.wizardBlock && !['trivia', 'questing'].includes(data.page) && (
          <div className="wizardWarning" role="status">
            {data.wizardBlock}
          </div>
        )}
        <View data={data} home={data.home} photos={photos} />
      </main>
      <Tooltip key={'tip-' + data.page} />
    </div>
  )
}

createRoot(document.getElementById('root'), { onUncaughtError: () => backend?.displayError() }).render(
  <App />,
)
