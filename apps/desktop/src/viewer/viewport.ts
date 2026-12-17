import { width, height, type Position } from './field.ts'

export type Size = { width: number, height: number }
export type Camera = { zoom: number, center: Position }
export const fitted: Camera = { zoom: 1, center: { x: width / 2, y: height / 2 } }
export const maxZoom = 16

const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(value, max))

// The camera center is in image space, independent of physical screen density.
// A pan never exposes extra space, even when only one axis is scrollable.
export function viewport(size: Size, camera: Camera) {
  const zoom = clamp(camera.zoom, 1, maxZoom)
  const scale = zoom * Math.min(size.width / width, size.height / height)
  const boundX = Math.min(width / 2, size.width / (2 * scale))
  const boundY = Math.min(height / 2, size.height / (2 * scale))
  const center = {
    x: clamp(camera.center.x, boundX, width - boundX),
    y: clamp(camera.center.y, boundY, height - boundY),
  }
  const left = size.width / 2 - center.x * scale
  const top = size.height / 2 - center.y * scale
  function pixelAt(screen: Position) {
    const x = Math.floor((screen.x - left) / scale)
    const y = Math.floor((screen.y - top) / scale)
    return x >= 0 && x < width && y >= 0 && y < height ? { x, y } : null
  }
  function project(pixel: Position) {
    return { x: left + (pixel.x + 0.5) * scale, y: top + (pixel.y + 0.5) * scale }
  }
  function zoomAt(factor: number, screen = { x: size.width / 2, y: size.height / 2 }) {
    const target = clamp(zoom * factor, 1, maxZoom)
    const offset = (1 - zoom / target) / scale
    return { zoom: target, center: {
      x: center.x + (screen.x - size.width / 2) * offset,
      y: center.y + (screen.y - size.height / 2) * offset,
    } }
  }
  return { zoom, scale, center, left, top, pixelAt, project, zoomAt }
}
