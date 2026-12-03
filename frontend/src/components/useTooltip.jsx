import { useCallback, useEffect, useState } from 'react'

// One tooltip per chart. `tipProps(lines)` goes on a mark; it shows on hover and on keyboard focus,
// value first. It is decoration for sighted users (aria-hidden): each mark's own text or label
// already carries the numbers. React escapes the lines, so labels from the API are safe.
export function useTooltip() {
  const [tip, setTip] = useState(null)
  const hide = useCallback(() => setTip(null), [])
  const tipProps = useCallback(
    (lines) => {
      const show = (event) => {
        if (!lines?.length) return
        const rect = event.currentTarget.getBoundingClientRect()
        const x = Math.min(Math.max(rect.left + rect.width / 2, 120), window.innerWidth - 120)
        setTip({ lines, x, y: rect.top })
      }
      return { onPointerEnter: show, onFocus: show, onPointerLeave: hide, onBlur: hide }
    },
    [hide],
  )

  // It is placed against the viewport, so it goes when the page scrolls.
  useEffect(() => {
    if (!tip) return undefined
    window.addEventListener('scroll', hide, { passive: true, capture: true })
    return () => window.removeEventListener('scroll', hide, { capture: true })
  }, [tip, hide])

  const element = tip ? (
    <div className="viz-tip" style={{ left: tip.x, top: tip.y }} aria-hidden="true">
      {tip.lines.map((line, i) => (
        <span key={i} className={i === 0 ? 'viz-tip-value' : 'viz-tip-line'}>
          {line}
        </span>
      ))}
    </div>
  ) : null
  return { tipProps, element, hide }
}
