import React, { useLayoutEffect, useRef } from 'react'

const reducedMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches

// Let the browser own vertical scrolling. Only capture a deliberate swipe
// from the leading edge of a detail page or the handle of a confirmation.
function useDismissDrag(horizontal, dismiss) {
  const gesture = useRef(null)
  function reset() {
    const drag = gesture.current
    if (!drag) return
    drag.node.removeAttribute('data-dragging')
    drag.node.style.removeProperty('--drag')
    gesture.current = null
  }
  useLayoutEffect(() => reset, [])
  function finish(event) {
    const drag = gesture.current
    if (!drag || drag.id !== event.pointerId) return
    const fast = event.timeStamp - drag.time < 250
    const threshold = fast ? 52 : Math.min(drag.extent * 0.28, 104)
    if (event.type === 'pointerup' && drag.distance >= threshold) dismiss()
    reset()
  }
  return {
    onPointerDown(event) {
      if (!event.isPrimary || event.button !== 0) return
      if (horizontal && (event.clientX > 42 || event.target.closest('input, select'))) return
      const node = event.currentTarget.parentElement
      gesture.current = {
        node,
        extent: horizontal ? node.clientWidth : node.clientHeight,
        animate: !reducedMotion(),
        id: event.pointerId,
        x: event.clientX,
        y: event.clientY,
        time: event.timeStamp,
        distance: 0,
      }
    },
    onPointerMove(event) {
      const drag = gesture.current
      if (!drag || drag.id !== event.pointerId) return
      const { node } = drag
      if (event.pointerType === 'mouse' && !event.buttons) return reset()
      const dx = event.clientX - drag.x,
        dy = event.clientY - drag.y
      const distance = horizontal ? dx : dy
      if (!node.hasAttribute('data-dragging')) {
        if (Math.max(Math.abs(dx), Math.abs(dy)) < 8) return
        if (distance <= Math.abs(horizontal ? dy : dx)) {
          gesture.current = null
          return
        }
        event.currentTarget.setPointerCapture(event.pointerId)
        node.setAttribute('data-dragging', '')
      }
      drag.distance = Math.max(0, distance)
      if (drag.animate) node.style.setProperty('--drag', Math.min(1, drag.distance / drag.extent))
    },
    onPointerUp: finish,
    onPointerCancel: finish,
  }
}

export function DetailPage({ back, children }) {
  const swipe = useDismissDrag(true, back)
  return (
    <div className="phonePage detailPage" {...swipe}>
      {children}
    </div>
  )
}

export function ActionSheet({ title, icon, cancel, children }) {
  const ref = useRef(null)
  useLayoutEffect(() => {
    const dialog = ref.current
    dialog.showModal()
    return () => dialog.close()
  }, [])
  function dismiss() {
    const dialog = ref.current
    const panel = dialog.firstElementChild
    if (panel.inert) return
    if (reducedMotion()) return cancel()
    panel.inert = true
    const motion = panel.animate(
      [{ transform: getComputedStyle(panel).transform }, { transform: 'translateY(100%)' }],
      { duration: 180, easing: 'ease-in', fill: 'forwards' },
    )
    motion.onfinish = () => {
      if (ref.current === dialog) cancel()
    }
  }
  const swipe = useDismissDrag(false, dismiss)
  return (
    <dialog
      className="shade"
      ref={ref}
      aria-labelledby="actionTitle"
      onCancel={(event) => {
        event.preventDefault()
        dismiss()
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) dismiss()
      }}
    >
      <section>
        <div className="sheetHandle" {...swipe}>
          {icon}
          <h2 id="actionTitle" tabIndex={-1}>
            {title}
          </h2>
        </div>
        {children}
        <button className="quiet" onClick={dismiss}>
          Cancel
        </button>
      </section>
    </dialog>
  )
}
