import { points, type PointId } from '../model.ts'

// Array order is the on-disk slot order. Names are display labels, never paths.
export const documents = [
  {
    name: 'mission.md',
    title: 'Mission brief',
    hint: 'Define the question, the comparison and the stopping rule for Field 07.',
    outline: [
      '# Field 07 · Synthetic mission',
      '',
      '## Question',
      'How does the candidate [E1] compare with the reference [E2] and control [E3]?',
      '',
      '## Expected pattern',
      '',
      '## Stopping rule',
      '',
    ].join('\n'),
  },
  {
    name: 'notebook.md',
    title: 'Field notebook',
    hint: 'Record an observation. Cite a point to link it to the generated field.',
    outline: [
      '# Field 07 · Notebook',
      '',
      '## Selected point',
      '',
      '## Observation',
      '',
      '## Alternative explanation',
      '',
      '## Next step',
      '',
    ].join('\n'),
  },
  {
    name: 'checks.md',
    title: 'Review checklist',
    hint: 'Note unresolved checks before interpreting this simulated field.',
    outline: [
      '# Field 07 · Review',
      '',
      '- [ ] Inspect the candidate [E1] in the viewer.',
      '- [ ] Check the reference [E2] at the same zoom.',
      '- [ ] Compare the control [E3].',
      '- [ ] List missing measurements.',
      '- [ ] Review linked evidence in the graph.',
      '',
    ].join('\n'),
  },
] as const

export const noteLimit = 32 * 1024
const encoder = new TextEncoder()

export function inspectNote(text: string) {
  const bytes = encoder.encode(text).length
  let error = ''
  if (/[\uD800-\uDFFF]/u.test(text)) error = 'Remove the incomplete Unicode character to save.'
  else if (/[\x00-\x08\x0b-\x1f\x7f-\x9f]/.test(text)) {
    error = 'Remove control characters to save. Tabs and line breaks are allowed.'
  } else if (bytes > noteLimit) {
    error = 'This note exceeds 32 KiB. Shorten it to save.'
  }
  return { bytes, error }
}

// Follow only literal citations to the shared fixtures. No Markdown renderer or URLs.
export function references(text: string) {
  return points.filter(({ id }) => text.includes('[' + id + ']'))
}

// Preserve selected prose and insert after it. DOM selection offsets are UTF-16.
export function cite(text: string, end: number, point: PointId) {
  if (!points.some(({ id }) => point === id)) throw new RangeError('Unknown point')
  if (!Number.isInteger(end) || end < 0 || end > text.length) throw new RangeError('Invalid caret')
  if (/[\uD800-\uDBFF]/.test(text.charAt(end - 1)) && /[\uDC00-\uDFFF]/.test(text.charAt(end))) {
    end++
  }
  const before = text.slice(0, end)
  const after = text.slice(end)
  // Check adjacent code units only. Unicode end anchors vary after astral glyphs.
  const left = /[^\s({\[]/.test(before.slice(-1)) ? ' ' : ''
  const right = /[^\s).,;:!?}\]]/.test(after.charAt(0)) ? ' ' : ''
  const prefix = before + left + '[' + point + ']' + right
  return { value: prefix + after, caret: prefix.length }
}
