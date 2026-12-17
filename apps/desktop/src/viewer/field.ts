import { points } from '../model.ts'

export const width = 640
export const height = 400
export type Position = { x: number, y: number }
export type Palette = 'Composite' | 'Mono' | 'Thermal'

// All buffers are generated in memory. The display transfer never changes the
// integer samples used for the cursor, profile and graph.
function synthesize() {
  let seed = 713
  function random() {
    seed = (Math.imul(1664525, seed) + 1013904223) >>> 0
    return seed / 4294967296
  }
  const lattice = Float32Array.from({ length: 256 * 256 }, random)
  const at = (x: number, y: number) => lattice[(y & 255) * 256 + (x & 255)]
  const mix = (a: number, b: number, t: number) => a + (b - a) * (t * t * (3 - 2 * t))
  function noise(x: number, y: number) {
    const i = Math.floor(x), j = Math.floor(y)
    return mix(mix(at(i, j), at(i + 1, j), x - i),
      mix(at(i, j + 1), at(i + 1, j + 1), x - i), y - j)
  }
  const counts = new Float32Array(width * height)
  const tone = new Float32Array(width * height)
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const index = y * width + x
      // Domain warping folds the filament edges at several scales.
      const u = x + 85 * noise(x / 155, y / 155) + 17 * noise(x / 24, y / 24)
      const v = y + 70 * noise(y / 93, x / 93) + 11 * noise(y / 19, x / 19)
      let dust = 0
      for (let octave = 1; octave <= 64; octave *= 2) {
        dust += (noise(octave * u / 97, octave * v / 97) - 0.5) / Math.sqrt(octave)
      }
      const lane = (v + 0.47 * u - 401) / 73
      const arc = Math.exp(-lane * lane)
      const clouds = arc * Math.max(0, 0.42 + dust)
      const ridge = Math.exp(-Math.abs(dust - 0.1) * 16) * arc
      counts[index] = 19 + 12 * noise(x / 150, y / 150) + 100 * clouds + 24 * ridge
        + (random() + random() + random() - 1.5) * (7 + 9 * clouds)
      tone[index] = Math.tanh(lane * 2 + dust * 2 - 0.7)
    }
  }

  function star(cx: number, cy: number, peak: number, sigma: number, hue: number) {
    const span = peak > 1300 ? 38 : Math.ceil(6 * sigma)
    for (let y = Math.max(0, Math.floor(cy - span)); y <= Math.min(height - 1, cy + span); y++) {
      for (let x = Math.max(0, Math.floor(cx - span)); x <= Math.min(width - 1, cx + span); x++) {
        const dx = x - cx, dy = y - cy
        const r2 = (dx * dx + dy * dy) / (sigma * sigma)
        const flare = peak > 1300 ? 0.08 * Math.exp(-Math.min(dx * dx, dy * dy) * 2 - Math.sqrt(r2) / 6) : 0
        const light = peak * (Math.exp(-r2 / 2) + 0.09 / (1 + r2 / 5) ** 1.6 + flare)
        const i = y * width + x
        tone[i] = (counts[i] * tone[i] + light * hue) / (counts[i] + light)
        counts[i] += light
      }
    }
  }
  for (let n = 0; n < 2350; n++) {
    const x = random() * width, y = random() * height
    if (points.some(p => Math.hypot(x - p.x, y - p.y) < 15)) continue
    const brightness = random() ** 7
    star(x, y, 28 + 600 * brightness, 0.42 + brightness * 0.42, random() * 2 - 1)
  }
  star(85, 284, 3400, 1.44, -0.6)
  star(511, 97, 3100, 1.62, 0.8)
  star(367, 332, 1600, 1.1, -0.4)
  star(points[0].x, points[0].y, 1070, 1.39, -0.8)
  star(points[1].x, points[1].y, 1950, 1.24, 0.6)
  return { data: Uint16Array.from(counts, Math.round), tone }
}

let frame: ReturnType<typeof synthesize> | undefined

export function sample({ x, y }: Position) {
  if (!Number.isInteger(x) || !Number.isInteger(y) || x < 0 || x >= width || y < 0 || y >= height) {
    return null
  }
  frame ??= synthesize()
  return frame.data[y * width + x]
}

export function readout({ x, y }: Position) {
  if (sample({ x, y }) === null || x < 12 || y < 12 || x >= width - 12 || y >= height - 12) {
    throw new RangeError('Aperture requires a 12 px margin')
  }
  let peak = 0, sum = 0, n = 0, sky = 0, m = 0
  const profile: number[] = []
  for (let dy = -12; dy <= 12; dy++) {
    for (let dx = -12; dx <= 12; dx++) {
      const value = sample({ x: x + dx, y: y + dy })!
      if (dy === 0) profile.push(value)
      const r2 = dx * dx + dy * dy
      if (r2 <= 25) {
        peak = Math.max(peak, value)
        sum += value
        n++
      } else if (r2 >= 64 && r2 <= 144) {
        sky += value
        m++
      }
    }
  }
  return { peak, background: Math.round(sky / m), net: Math.round(sum - n * sky / m), profile }
}

export function renderPixels(palette: Palette, exposure: number) {
  frame ??= synthesize()
  const { data, tone } = frame
  const rgba = new Uint8ClampedArray(4 * data.length)
  const gain = 2 ** exposure
  for (let i = 0; i < data.length; i++) {
    const t = Math.asinh(Math.max(0, data[i] - 17) * gain / 34) / 3.55
    const color = tone[i] * Math.max(0, 1 - t)
    const k = 4 * i
    if (palette === 'Composite') {
      rgba[k] = 4 + 255 * t * (0.93 + 0.86 * color)
      rgba[k + 1] = 8 + 255 * t * (0.94 - 0.12 * color)
      rgba[k + 2] = 14 + 255 * t * (1.04 - 0.78 * color)
    } else if (palette === 'Mono') {
      rgba[k] = rgba[k + 1] = rgba[k + 2] = 255 * t
    } else {
      rgba[k] = 490 * t
      rgba[k + 1] = 370 * t - 65
      rgba[k + 2] = 95 * Math.sin(Math.min(1, t * 1.7) * Math.PI) + Math.max(0, t - 0.7) * 750
    }
    rgba[k + 3] = 255
  }
  return rgba
}
