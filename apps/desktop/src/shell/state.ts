import type { Snapshot, Limits } from '../model.ts'
import { profilesValid } from '../compute/profiles.ts'
import { inspectNote } from '../files/notes.ts'

export type Workspace = { snapshot: Snapshot, limits: Limits, smoke: boolean }
export const limits: Limits = {
  tokens: 10000, cost: 100, data_bytes: 268435456, memory_bytes: 1073741824,
  wall_seconds: 120, cpu_seconds: 120, gpu_seconds: 0,
}

export function validate(value: unknown): Snapshot {
  const data = value as Snapshot
  if (!data || Object.keys(data).sort().join() !== 'notes,profiles,revision'
    || !Number.isSafeInteger(data.revision) || data.revision < 0
    || !Array.isArray(data.notes) || data.notes.length !== 3
    || !data.notes.every(note => typeof note === 'string' && !inspectNote(note).error)
    || !profilesValid(data.profiles)) throw new Error('Invalid workspace. Saved data left untouched.')
  return data
}

export function replaceNote(notes: Snapshot['notes'], index: number, text: string) {
  if (!Number.isInteger(index) || index < 0 || index >= notes.length) throw new Error('Invalid file.')
  const next: Snapshot['notes'] = [...notes]
  next[index] = text
  return next
}

export const clamp = (n: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, n))

// Keep 480 px for the instrument. Narrow windows show one drawer at a time.
export function panes(width: number, left: number, right: number, showLeft: boolean, showRight: boolean) {
  const room = width - 480
  const side = showLeft && room >= 180 ? clamp(left, 180, Math.min(270, room)) : 0
  const chat = showRight && room - side >= 300 ? clamp(right, 300, Math.min(480, room - side)) : 0
  return { side, chat }
}
