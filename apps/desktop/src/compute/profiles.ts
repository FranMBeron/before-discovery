import type { Profile } from '../model.ts'

export type Kind = Profile['kind']
export type Draft = Record<'label' | 'cores' | 'memory', string>
type Errors = Partial<Draft>
type Parsed = { profile: Profile, errors?: never } | { profile?: never, errors: Errors }

// These slots and limits mirror the native store. Never accept an endpoint or command.
const slots: Kind[] = ['local', 'vps', 'tailscale']
const labelPattern = /^[A-Za-z0-9][A-Za-z0-9 -]{0,31}$/
const validLabel = (text: string) => labelPattern.test(text) && text === text.trim()
const inRange = (n: number, max: number) => Number.isInteger(n) && n >= 1 && n <= max

export function draftOf(profile: Profile): Draft {
  return { label: profile.label, cores: String(profile.cores), memory: String(profile.memory) }
}

export function parseDraft(kind: Kind, draft: Draft): Parsed {
  if (!slots.includes(kind)) throw new Error('Unknown profile slot')
  const errors: Errors = {}
  if (typeof draft.label !== 'string' || !validLabel(draft.label)) {
    errors.label = 'Use 1–32 letters, digits, spaces or hyphens. Start with a letter or digit and omit trailing spaces.'
  }
  const cores = Number(draft.cores)
  const memory = Number(draft.memory)
  if (!inRange(cores, 64) || String(cores) !== draft.cores) errors.cores = 'Enter a whole number from 1 to 64.'
  if (!inRange(memory, 256) || String(memory) !== draft.memory) errors.memory = 'Enter a whole number from 1 to 256.'
  if (Object.keys(errors).length) return { errors }
  return { profile: { kind, label: draft.label, cores, memory } }
}

export function profilesValid(value: unknown): value is Profile[] {
  if (!Array.isArray(value) || value.length !== slots.length) return false
  return slots.every((kind, index) => {
    const row = value[index]
    return row !== null && typeof row === 'object' && !Array.isArray(row) &&
      Object.keys(row).length === 4 &&
      ['kind', 'label', 'cores', 'memory'].every(key => Object.hasOwn(row, key)) &&
      row.kind === kind && typeof row.label === 'string' &&
      validLabel(row.label) && inRange(row.cores, 64) && inRange(row.memory, 256)
  })
}

export function replaceProfile(current: Profile[], profile: Profile): Profile[] {
  if (!profilesValid(current) || !slots.includes(profile.kind)) throw new Error('Invalid profile set')
  const next = current.map(item => item.kind === profile.kind ? profile : item)
  if (!profilesValid(next)) throw new Error('Invalid profile')
  return next
}

// Invented requirements. This only compares numbers, never queries a host.
export const workloads = {
  preview: { name: 'Field preview', cores: 2, memory: 4 },
  stack: { name: 'Frame stack', cores: 8, memory: 16 },
} as const

export type Workload = keyof typeof workloads

export function checkCapacity(profile: Profile, task: Workload) {
  const { cores, memory } = workloads[task]
  return {
    cores: profile.cores - cores,
    memory: profile.memory - memory,
    fits: profile.cores >= cores && profile.memory >= memory,
  }
}
