import { type PointId, points } from '../model.ts'
import { readout } from '../viewer/field.ts'
import { inspectNote } from '../files/notes.ts'

// A snapshot of the aperture data, independent of palette and zoom.
// Existing prose and other unsaved notes must survive every capture.
export function capture(draft: string, point: PointId) {
  const target = points.find(p => p.id === point)
  if (!target) throw new Error('Unknown aperture.')
  const { peak, background, net } = readout(target)
  const block = [
    '### [' + point + '] ' + target.label + ' · synthetic frame 07',
    'Pixel (' + target.x + ', ' + target.y + ') · radius 5 px',
    'Peak ' + peak + ' ADU · background ' + background + ' ADU (8–12 px ring)',
    'Net flux ' + net + ' ADU',
  ].join('\n')
  const offset = draft.indexOf(block)
  if (offset >= 0) return { text:draft, offset, length:block.length }
  const prefix = draft + (draft.length === 0 || draft.endsWith('\n\n') ? '' : draft.endsWith('\n') ? '\n' : '\n\n')
  const text = prefix + block + '\n'
  if (inspectNote(text).error) throw new Error('Cannot append this measurement. Review notebook.md and its 32 KiB limit.')
  return { text, offset:prefix.length, length:block.length }
}
