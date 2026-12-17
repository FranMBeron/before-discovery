import {
  useEffect, useLayoutEffect, useRef, useState,
  type KeyboardEvent, type PointerEvent,
} from 'react'
import {
  ArrowUpRight, ChevronDown, CircleDot, Focus, Grid2x2, Image as ImageIcon,
  ImageOff, Maximize, Minus, Orbit, Plus, SunMedium,
} from 'lucide-react'
import { points, type Link, type PointId } from '../model.ts'
import {
  width, height, renderPixels, readout, sample,
  type Palette, type Position,
} from './field.ts'
import { fitted, maxZoom, viewport } from './viewport.ts'
import './viewer.css'

function Raster({ palette, exposure }: { palette: Palette, exposure: number }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [error, setError] = useState(false)
  useEffect(() => {
    const ctx = canvas.current?.getContext('2d')
    if (!ctx) {
      setError(true)
      return
    }
    ctx.putImageData(new ImageData(renderPixels(palette, exposure), width, height), 0, 0)
  }, [palette, exposure])
  if (error) return <span role="alert">Image canvas unavailable</span>
  return <canvas ref={canvas} width={width} height={height} role="img"
    aria-label="Generated star field with a diagonal band of clouds. Three apertures in Field 07." />
}

function Trace({ profile, peak, background }: ReturnType<typeof readout>) {
  const y = (n: number) => 39 - 35 * n / Math.max(peak, ...profile, 1)
  const line = profile.map((n, i) => `${i * 6},${y(n)}`).join(' ')
  return <svg className="fv-trace" role="img" aria-label="Horizontal pixel profile, 25 samples in ADU"
    viewBox="0 0 144 42" preserveAspectRatio="none">
    <title>Row profile · ±12 px · dashed line at mean background</title>
    <path d={`M0,42 L${line} L144,42Z`} fill="currentColor" opacity=".09" />
    <path d={`M0 ${y(background)}h144`} stroke="var(--muted)" strokeDasharray="3 3" />
    <polyline points={line} stroke="currentColor" strokeWidth="1.5" fill="none" strokeLinejoin="round" />
    <circle cx="72" cy={y(profile[12])} r="2.5" fill="currentColor" />
  </svg>
}

function Measurements({ point, select, open }: Link) {
  const target = points.find(p => p.id === point)!
  const data = readout(target)
  return <section className="fv-readout" aria-label="Aperture measurement">
    <div className="fv-row">
      <label className="fv-choice fv-target">
        <CircleDot size={15} aria-hidden />
        <select aria-label="Aperture" value={point} onChange={e => select(e.target.value as PointId)}>
          {points.map(p => <option key={p.id} value={p.id}>{p.id} · {p.label}</option>)}
        </select>
        <ChevronDown size={13} aria-hidden />
      </label>
      <span className="fv-position">x {target.x} &nbsp; y {target.y}</span>
      <button type="button" className="fv-graph" onClick={() => open('graph')}>
        Open in graph <ArrowUpRight size={14} aria-hidden />
      </button>
    </div>
    <div className="fv-row fv-data" aria-live="polite">
      <Trace {...data} />
      <dl>
        <div title="Maximum within 5 px"><dt>Peak</dt><dd>{data.peak} <small>ADU</small></dd></div>
        <div title="Mean in the annulus 8–12 px from the center"><dt>Background</dt><dd>{data.background} <small>ADU</small></dd></div>
        <div title="5 px aperture sum after subtracting the annulus mean">
          <dt>Net flux · r 5 px</dt><dd>{data.net.toLocaleString('en-US')} <small>ADU</small></dd>
        </div>
      </dl>
    </div>
  </section>
}

type Drag = { pointer: number, start: Position, center: Position }
const relative = (e: PointerEvent<HTMLDivElement>) => {
  const rect = e.currentTarget.getBoundingClientRect()
  return { x: e.clientX - rect.left, y: e.clientY - rect.top }
}

function apertureCenter(id: PointId) {
  const { x, y } = points.find(p => p.id === id)!
  return { x: x + 0.5, y: y + 0.5 }
}

export default function Viewer({ point, select, open, reveal, loaded, setLoaded }: Link & {
  reveal: number, loaded: boolean, setLoaded:(loaded:boolean) => void
}) {
  const stage = useRef<HTMLDivElement>(null)
  const drag = useRef<Drag | null>(null)
  const [size, setSize] = useState({ width, height })
  const [camera, setCamera] = useState(fitted)
  const [cursor, setCursor] = useState<Position | null>(null)
  const [grid, setGrid] = useState(false)
  const [markers, setMarkers] = useState(true)
  const [palette, setPalette] = useState<Palette>('Composite')
  const [exposure, setExposure] = useState(0)
  const view = viewport(size, camera)
  const pixel = cursor && view.pixelAt(cursor)
  const scaleBar = [100, 50, 25, 10, 5, 2, 1].find(n => n * view.scale <= 90) ?? 1

  // An external link can re-open the same aperture after panning it offscreen.
  useLayoutEffect(() => {
    setLoaded(true)
    setMarkers(true)
    setCamera(c => ({ zoom: c.zoom, center: apertureCenter(point) }))
  }, [point, reveal, setLoaded])

  useLayoutEffect(() => {
    const element = stage.current!
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      if (width > 0 && height > 0) setSize({ width, height })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const element = stage.current!
    if (!loaded) return
    function wheel(e: WheelEvent) {
      if (!e.deltaY) return
      e.preventDefault()
      const rect = element.getBoundingClientRect()
      const anchor = { x: e.clientX - rect.left, y: e.clientY - rect.top }
      const delta = e.deltaY * (e.deltaMode === 0 ? 1 : 16)
      const factor = Math.exp(-Math.max(-120, Math.min(delta, 120)) * 0.005)
      setCamera(c => viewport(size, c).zoomAt(factor, anchor))
    }
    element.addEventListener('wheel', wheel, { passive: false })
    return () => element.removeEventListener('wheel', wheel)
  }, [loaded, size])

  function choose(id: PointId) {
    setCamera({ zoom: view.zoom, center: apertureCenter(id) })
    setMarkers(true)
    select(id)
  }

  function zoomIn() {
    setCamera(view.zoom === 1 && markers
      ? { zoom: 2, center: apertureCenter(point) }
      : view.zoomAt(2))
  }

  function move(e: PointerEvent<HTMLDivElement>) {
    if (!loaded) return
    const pos = relative(e)
    setCursor(pos)
    const held = drag.current
    if (held?.pointer !== e.pointerId) return
    setCamera({ zoom: view.zoom, center: {
      x: held.center.x - (pos.x - held.start.x) / view.scale,
      y: held.center.y - (pos.y - held.start.y) / view.scale,
    } })
  }

  function keyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (e.altKey || e.metaKey || e.ctrlKey) return
    const step = 48 / view.scale
    const { x, y } = view.center
    switch (e.key) {
      case '0': setCamera(fitted); break
      case '+': case '=': zoomIn(); break
      case '-': setCamera(view.zoomAt(0.5)); break
      case 'ArrowLeft': setCamera({ zoom: view.zoom, center: { x: x - step, y } }); break
      case 'ArrowRight': setCamera({ zoom: view.zoom, center: { x: x + step, y } }); break
      case 'ArrowUp': setCamera({ zoom: view.zoom, center: { x, y: y - step } }); break
      case 'ArrowDown': setCamera({ zoom: view.zoom, center: { x, y: y + step } }); break
      default: return
    }
    e.preventDefault()
  }

  return <section className="fv" aria-label="Scientific viewer">
    <header className="fv-row fv-toolbar">
      <label className="fv-choice">
        <ImageIcon size={15} aria-hidden />
        <select aria-label="Frame" value={loaded ? 'Frame 07' : 'No frame'} onChange={e => {
          setLoaded(e.target.value === 'Frame 07')
          setCursor(null)
          setCamera(fitted)
        }}>
          <option>Frame 07</option><option>No frame</option>
        </select>
        <ChevronDown size={13} aria-hidden />
      </label>
      <span className="fv-flag">Synthetic</span>
      {loaded && <>
        <div className="fv-zoom">
          <button type="button" title="Zoom out" aria-label="Zoom out" disabled={view.zoom <= 1}
            onClick={() => setCamera(view.zoomAt(0.5))}><Minus size={15} /></button>
          <span title="Magnification relative to fit">{Math.round(100 * view.zoom)}%</span>
          <button type="button" title="Zoom in" aria-label="Zoom in" disabled={view.zoom >= maxZoom}
            onClick={zoomIn}><Plus size={15} /></button>
        </div>
        <button type="button" title="Fit to view (0)" aria-label="Fit to view"
          onClick={() => setCamera(fitted)}><Maximize size={15} /></button>
        <span className="fv-divider" />
        <button type="button" title="Grid · 40 px" aria-label="Grid" aria-pressed={grid}
          onClick={() => setGrid(v => !v)}><Grid2x2 size={15} /></button>
        <button type="button" title="Markers" aria-label="Markers" aria-pressed={markers}
          onClick={() => setMarkers(v => !v)}><Focus size={16} /></button>
      </>}
    </header>
    <div className="fv-body" data-loaded={loaded}>
      <div className="fv-stage" ref={stage} tabIndex={loaded ? 0 : -1} role="group"
        aria-label="Frame viewport. Scroll or press plus and minus to zoom. Drag or use arrow keys to pan. Press zero to fit."
        onKeyDown={loaded ? keyDown : undefined}
        onPointerDown={e => {
          if (!loaded || e.button !== 0 || !e.isPrimary) return
          e.currentTarget.setPointerCapture(e.pointerId)
          drag.current = { pointer: e.pointerId, start: relative(e), center: view.center }
        }}
        onPointerMove={move}
        onPointerLeave={() => setCursor(null)}
        onLostPointerCapture={() => { drag.current = null }}>
        {loaded ? <>
          <div className="fv-plane" style={{
            left: view.left, top: view.top, width: view.scale * width, height: view.scale * height,
            imageRendering: view.scale > 2 ? 'pixelated' : 'auto',
          }}>
            <Raster palette={palette} exposure={exposure} />
            {grid && <div className="fv-grid" />}
          </div>
          {markers && points.map(p => {
            const { x, y } = view.project(p)
            if (x < 0 || x > size.width || y < 0 || y > size.height) return null
            return <button type="button" className="fv-marker" key={p.id}
              aria-label={`${p.id} ${p.label}`} aria-pressed={point === p.id}
              style={{ left: x, top: y, width: Math.max(28, view.scale * 10) }}
              onPointerDown={e => e.stopPropagation()} onClick={() => choose(p.id)}>
              <span data-side={x > size.width - 128 ? 'left' : 'right'}>{p.id}{point === p.id && ' · ' + p.label}</span>
            </button>
          })}
          <div className="fv-scale" aria-hidden="true" style={{ width: scaleBar * view.scale }}>{scaleBar} px</div>
          <div className="fv-cursor">
            {pixel ? `x ${pixel.x}   y ${pixel.y}   ${sample(pixel)} ADU` : `${width} × ${height} px`}
          </div>
        </> : <div className="fv-empty">
          <ImageOff size={28} aria-hidden />
          <strong>No frame selected</strong>
          <button type="button" onClick={() => setLoaded(true)}>Load synthetic frame</button>
        </div>}
      </div>
      {loaded && <>
        <div className="fv-row fv-adjust">
          <label className="fv-choice">
            <Orbit size={15} aria-hidden />
            <select aria-label="Color map" value={palette} onChange={e => setPalette(e.target.value as Palette)}>
              <option>Composite</option><option>Mono</option><option>Thermal</option>
            </select>
            <ChevronDown size={13} aria-hidden />
          </label>
          <label className="fv-exposure">
            <SunMedium size={16} aria-hidden />
            <span>Exposure</span>
            <input type="range" min="-2" max="2" step="0.1" value={exposure} aria-label="Exposure"
              onChange={e => setExposure(e.target.valueAsNumber)} />
            <output>{exposure > 0 ? '+' : ''}{exposure.toFixed(1)} EV</output>
          </label>
        </div>
        <Measurements point={point} select={choose} open={open} />
      </>}
    </div>
  </section>
}
