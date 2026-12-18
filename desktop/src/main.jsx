import React, { useState, useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { routes, pages, nav } from './ui'
import { Home, Trivia, Garden, Farm } from './pages'
import { Pets } from './pets'
import { Gear } from './gear'
import { backend, connect } from './bridge'
import './styles.css'

const screens = { home: Home, trivia: Trivia, gardening: Garden, farming: Farm, pets: Pets, gear: Gear }

function Navigation({ current, disabled }) {
  const [hovered, setHovered] = useState(null)
  const active = pages.findIndex((name) => name.toLowerCase() === current)
  const preview = disabled ? null : hovered
  return (
    <nav aria-label="Launcher" style={{ '--marker': preview ?? active }}>
      {pages.map((page, index) => {
        const Icon = routes[page]
        return (
          <button
            aria-current={index === active ? 'page' : undefined}
            aria-label={page}
            key={page}
            disabled={disabled}
            onPointerEnter={() => setHovered(index)}
            onPointerLeave={() => setHovered(null)}
            onClick={() => nav(page)}
          >
            <Icon size={17} aria-hidden />
            <span aria-hidden>{page}</span>
          </button>
        )
      })}
    </nav>
  )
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
      <main key={data.page} className="enter">
        <View data={data} home={data.home} photos={photos} />
      </main>
    </div>
  )
}

createRoot(document.getElementById('root'), { onUncaughtError: () => backend?.displayError() }).render(
  <App />,
)
