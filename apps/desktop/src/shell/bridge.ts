import { invoke } from '@tauri-apps/api/core'
import type { Snapshot } from '../model'
import { validate, type Workspace } from './state'

const browser = import.meta.env.MODE === 'browser'

export async function exportReview(text: string): Promise<string> {
  if (!browser) return invoke<string>('export_review', {text})
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([text], {type:'application/json'}))
  link.download = 'review.json'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  return link.download
}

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

// The host exposes this flag only in a disposable smoke build.
// Reload WKWebView to exercise both initial mount and rehydration over IPC.
export async function smoke(snapshot: Snapshot) {
  if (snapshot.revision === 0) {
    const first: Snapshot = {
      ...snapshot, notes: ['Fixture', '', ''],
      profiles: snapshot.profiles.map(p => p.kind === 'vps' ? {...p, cores:9} : p),
    }
    await save(first)
    const worksheet = await exportReview(JSON.stringify({
      schema:'bd.review.v1', venue:'aas', status:'local-draft', metadata:{}, manuscript:'Fixture'
    }))
    if (!worksheet.endsWith('.json')) throw new Error('Missing export')
    const invalid = [
      first, // stale revision
      { ...first, revision:1, notes:['\0','',''] },
      { ...first, revision:1, path:'extra' },
      { ...first, revision:1, profiles:[{...first.profiles[0], cores:0}, ...first.profiles.slice(1)] },
    ]
    for (const bad of invalid) {
      const accepted = await invoke('save_workspace', { snapshot:bad }).then(() => true, () => false)
      if (accepted) throw new Error('Unexpected write')
    }
    window.location.reload()
    return false
  }
  if (snapshot.revision !== 1 || snapshot.notes[0] !== 'Fixture' || snapshot.profiles[1].cores !== 9) {
    throw new Error('Restart mismatch')
  }
  const raster = document.querySelector('canvas')?.getContext('2d')
  if (!raster || raster.getImageData(318,196,1,1).data[3] !== 255 || !document.querySelector('main')?.clientWidth) {
    throw new Error('Missing view')
  }
  const nextFrame = () => new Promise<void>(resolve => requestAnimationFrame(() => resolve()))
  document.querySelector<HTMLButtonElement>('.fv-marker[aria-label="E2 Reference"]')?.click()
  await nextFrame()
  document.querySelector<HTMLButtonElement>('.fv-graph')?.click()
  await nextFrame()
  const marker = document.querySelector<HTMLButtonElement>('[data-node=E2]')
  if (!marker?.offsetWidth || marker.getAttribute('aria-pressed') !== 'true') throw new Error('Graph mismatch')
  document.querySelector<HTMLButtonElement>('.capture')?.click()
  await nextFrame()
  const draft = document.querySelector<HTMLTextAreaElement>('textarea[aria-label="notebook.md"]')
  if (!draft?.offsetWidth || !draft.value.includes('[E2] Reference')) throw new Error('Missing notebook draft')
  return true
}
