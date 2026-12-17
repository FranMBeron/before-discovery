import { invoke } from '@tauri-apps/api/core'
import type { Snapshot } from '../model'
import { validate, type Workspace } from './state'

const browser = import.meta.env.MODE === 'browser'

export async function load(): Promise<Workspace> {
  if (browser) return (await import('./browser')).load()
  const data = await invoke<Workspace>('load_workspace')
  validate(data.snapshot)
  return data
}

export async function save(snapshot: Snapshot): Promise<Snapshot> {
  validate(snapshot)
  if (browser) return (await import('./browser')).save(snapshot)
  return validate(await invoke<Snapshot>('save_workspace', { snapshot }))
}

// Only reached in the isolated smoke binary. Exercise real native rejections.
export async function smoke(snapshot: Snapshot) {
  const first = { ...snapshot, notes: ['Fixture', '', ''] } satisfies Snapshot
  await save(first)
  for (const invalid of [first, { ...first, revision:1, notes:['\0','',''] }, { ...first, revision:1, path:'extra' }]) {
    const accepted = await invoke('save_workspace', { snapshot:invalid }).then(() => true, () => false)
    if (accepted) throw new Error('Unexpected write')
  }
  if ((await load()).snapshot.notes[0] !== 'Fixture') throw new Error('Restart mismatch')
  if (!document.querySelector('canvas') || !document.querySelector('main')?.clientWidth) throw new Error('Missing view')
}
