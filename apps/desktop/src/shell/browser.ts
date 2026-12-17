// Test build only. Production has no browser storage fallback.
import type { Snapshot } from '../model.ts'
import { validate, limits } from './state.ts'

const key = 'bd-fixture-v1'
export async function load() {
  const raw = localStorage.getItem(key)
  const snapshot = validate(raw === null ? {
    revision: 0, notes: ['', '', ''],
    profiles: [
      { kind:'local', label:'Local Mac', cores:8, memory:16 },
      { kind:'vps', label:'Remote Lab', cores:4, memory:8 },
      { kind:'tailscale', label:'Mesh Lab', cores:4, memory:8 },
    ]
  } : JSON.parse(raw))
  return { snapshot, limits, smoke: false }
}

export async function save(input: Snapshot) {
  if ((await load()).snapshot.revision !== input.revision) throw new Error('Workspace changed. Reload before saving.')
  const saved = validate({ ...input, revision:input.revision + 1 })
  localStorage.setItem(key, JSON.stringify(saved))
  return saved
}
