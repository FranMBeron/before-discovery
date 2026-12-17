import test from 'node:test'
import assert from 'node:assert/strict'
import { cite, documents, inspectNote, noteLimit, references } from './notes.ts'

test('the fixed mission, notebook and review slots have valid, distinct outlines', () => {
  assert.deepEqual(documents.map(doc => doc.name), ['mission.md', 'notebook.md', 'checks.md'])
  assert.equal(new Set(documents.map(doc => doc.outline)).size, 3)
  for (const doc of documents) assert.equal(inspectNote(doc.outline).error, '')
})

test('empty notes and exactly 32 KiB of multibyte text are valid', () => {
  assert.deepEqual(inspectNote(''), { bytes: 0, error: '' })
  const full = '🪐'.repeat(noteLimit / 4)
  assert.deepEqual(inspectNote(full), { bytes: 32768, error: '' })
  assert.match(inspectNote(full + 'x').error, /32 KiB/)
})

test('validation matches Rust control and Unicode rules', () => {
  for (let code = 0; code <= 159; code++) {
    const allowed = code === 9 || code === 10 || (code >= 32 && code <= 126)
    assert.equal(!inspectNote(String.fromCharCode(code)).error, allowed, String(code))
  }
  for (const malformed of ['\udc00', '\ud800', 'a\ud800x', '\ud800\ud800\udc00']) {
    assert.match(inspectNote(malformed).error, /Unicode/)
  }
})

test('only known, literal citations become navigation targets, once per point', () => {
  const body = 'E1 [E2] [E100] [e1] [E2] [E3] [../mission] <script> [x](file:///tmp)'
  assert.deepEqual(references(body).map(p => p.id), ['E2', 'E3'])
  assert.deepEqual(references(''), [])
})

test('inserting a citation preserves text and places the caret by punctuation', () => {
  assert.deepEqual(cite('', 0, 'E1'), { value: '[E1]', caret: 4 })
  assert.deepEqual(cite('See.', 3, 'E2'), { value: 'See [E2].', caret: 8 })
  assert.deepEqual(cite('See now.', 4, 'E3'), { value: 'See [E3] now.', caret: 9 })
  assert.deepEqual(cite('()', 1, 'E1'), { value: '([E1])', caret: 5 })
  assert.deepEqual(cite('🪐', 1, 'E2'), { value: '🪐 [E2]', caret: 7 })
  assert.deepEqual(cite('Draft🪐', 7, 'E2'), { value: 'Draft🪐 [E2]', caret: 12 })
  assert.deepEqual(cite('🪐🪐', 2, 'E1'), { value: '🪐 [E1] 🪐', caret: 8 })
})

test('unknown references and invalid caret offsets fail closed', () => {
  for (const offset of [-1, 2, 0.5, NaN]) assert.throws(() => cite('x', offset, 'E1'), RangeError)
  // @ts-expect-error Deliberately exercise an untyped caller.
  assert.throws(() => cite('', 0, '../../notes'), RangeError)
})
