import { useEffect, useState, type CSSProperties, type ReactNode } from 'react'
import './opening.css'

const orbitMs = 2300

// Deterministic positions keep the stars still relative to one another on resize.
function sky() {
  let seed = 713
  function random() {
    seed = (Math.imul(1664525, seed) + 1013904223) >>> 0
    return seed / 2 ** 32
  }
  return [260, 105, 34].map((count, layer) => (
    <svg key={layer} className="opening-stars" aria-hidden="true">
      {Array.from({ length:count }, (_, id) => (
        <circle key={id} cx={random() * 100 + '%'} cy={random() * 100 + '%'}
          r={0.34 + random() * 0.41 + layer * 0.21} opacity={0.28 + random() * 0.65}
          fill={['#fff', '#c8e5ff', '#ffe4c7'][Math.floor(random() * 3)]}/>
      ))}
    </svg>
  ))
}

const stars = sky()

function Monogram() {
  return <svg className="opening-mark" viewBox="-170 -170 340 340" aria-hidden="true">
    <defs>
      <linearGradient id="bd-light" x2="0" y2="1">
        <stop stopColor="#fff"/><stop offset="0.58" stopColor="#f7fbff"/>
        <stop offset="1" stopColor="#c1d8e4"/>
      </linearGradient>
      <radialGradient id="bd-world" cx="26%" cy="24%" r="76%">
        <stop stopColor="#f4ffff"/><stop offset=".24" stopColor="#a5eee8"/>
        <stop offset=".54" stopColor="#45aabb"/><stop offset=".81" stopColor="#164064"/>
        <stop offset="1" stopColor="#071425"/>
      </radialGradient>
      <radialGradient id="bd-atmosphere">
        <stop stopColor="#51cbec" stopOpacity=".38"/><stop offset="1" stopColor="#51cbec" stopOpacity="0"/>
      </radialGradient>
      <linearGradient id="bd-tail" x1="0" y1="0" x2="1" y2=".7">
        <stop stopColor="#84cffe" stopOpacity="0"/><stop offset="1" stopColor="#95f5eb"/>
      </linearGradient>
      <clipPath id="bd-globe"><circle r="14"/></clipPath>
    </defs>
    <g fill="url(#bd-light)" fillRule="evenodd" aria-label="bD">
      <path d="M-62 -37h15v25a26 26 0 0 1 14-4C-17-16-6-5-6 11S-18 38-34 38-62 27-62 10Zm15 48a13 13 0 1 0 26 0 13 13 0 1 0-26 0"/>
      <path d="M1-37h24C49-37 65-22 65 0S49 37 25 37H1Zm16 15v44h8C40 22 49 14 49 0S40-22 25-22Z"/>
    </g>
    <g transform="rotate(-24) scale(1 .8)">
      <circle r="123" fill="none" stroke="#abdaff" strokeOpacity=".21" strokeWidth=".85"/>
      <g className="opening-orbit">
        <path d="M-61.5-106.52A123 123 0 0 1 123 0" fill="none" stroke="url(#bd-tail)" strokeWidth="1.5"/>
        <g transform="translate(123 0)">
          {/* Cancel the orbital rotation before undoing the foreshortening. */}
          <g className="opening-counter">
            <g className="opening-planet" transform="scale(1 1.25)">
              <circle r="33" fill="url(#bd-atmosphere)"/>
              <ellipse rx="23" ry="4.6" fill="none" stroke="#6d98b6" strokeWidth="1.6"/>
              <circle r="14" fill="url(#bd-world)" stroke="#abd7ff" strokeOpacity=".32" strokeWidth=".6"/>
              <g clipPath="url(#bd-globe)" fill="none">
                <path d="M-15-8Q-2-4 14-8M-16-5Q-2-1 14-5" stroke="#fff" strokeOpacity=".23"/>
                <path d="M-16-3Q-4 1 14-3" stroke="#143768" strokeOpacity=".24" strokeWidth="2"/>
                <path d="M-16 6Q-2 10 14 6" stroke="#7eefff" strokeOpacity=".18" strokeWidth="2"/>
              </g>
              <path d="M-23 0a23 4.6 0 0 0 46 0" fill="none" stroke="#cfefff" strokeWidth="1.6"/>
            </g>
          </g>
        </g>
      </g>
    </g>
  </svg>
}

// Start loading immediately. A slow IPC read keeps the orbit alive, while
// a failed read replaces the entire opening with the existing retry screen.
export default function Opening({ children }: { children?: ReactNode }) {
  const [elapsed, setElapsed] = useState(false)
  const [done, setDone] = useState(false)
  const closing = elapsed && !!children

  useEffect(() => {
    if (elapsed) return
    const skip = () => setElapsed(true)
    const key = (event: KeyboardEvent) => {
      if (event.key === 'Escape' || event.key === 'Enter') skip()
    }
    const motion = matchMedia('(prefers-reduced-motion: reduce)')
    if (motion.matches) skip()
    const timer = window.setTimeout(skip, orbitMs)
    motion.addEventListener('change', skip)
    window.addEventListener('keydown', key)
    return () => {
      window.clearTimeout(timer)
      motion.removeEventListener('change', skip)
      window.removeEventListener('keydown', key)
    }
  }, [elapsed])

  useEffect(() => {
    if (!closing) return
    const timer = window.setTimeout(() => setDone(true), 240)
    return () => window.clearTimeout(timer)
  }, [closing])

  return <>
    {closing && children}
    {!done && <div className="opening" data-closing={closing} onClick={() => setElapsed(true)}
      style={{ '--orbit':orbitMs + 'ms' } as CSSProperties} role="status" aria-label="Opening Before Discovery">
      {stars}
      <Monogram/>
    </div>}
  </>
}
