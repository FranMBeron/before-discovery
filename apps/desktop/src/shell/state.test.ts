import { capture } from './capture.ts'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { panes, replaceNote, validate } from './state.ts'
import { load, save } from './browser.ts'

test('draft replacement preserves uncommitted siblings and rejects unknown slots', () => {
  const notes = replaceNote(['a','',''], 2, 'c')
  assert.deepEqual(replaceNote(notes, 1, 'b'), ['a','b','c'])
  assert.deepEqual(notes, ['a','','c'])
  assert.throws(() => replaceNote(notes, -1, ''))
})

test('splitter constraints leave room for measurements', () => {
  for (let width = 800; width <= 1700; width++) {
    for (const show of [true,false]) {
      const { side, chat } = panes(width, 500, 600, show, true)
      assert.ok(width - side - chat >= 480)
      assert.ok(!side || (side >= 180 && side <= 270))
      assert.ok(!chat || (chat >= 300 && chat <= 480))
    }
  }
})

test('test transport reopens, rejects stale and corrupt writes, preserves corrupt storage', async () => {
  let raw: string | null = null
  Object.defineProperty(globalThis, 'localStorage', {value:{
    getItem: () => raw, setItem: (_:string, value:string) => {raw = value}
  }})
  const { snapshot } = await load()
  await save(snapshot)
  assert.equal((await load()).snapshot.revision, 1)
  await assert.rejects(save(snapshot))
  for (const patch of [{notes:['','','\0']},{revision:-1},{path:'x'},{profiles:[]}]) {
    assert.throws(() => validate({...snapshot,...patch}))
  }
  raw = '{'
  await assert.rejects(load())
  await assert.rejects(save(snapshot))
  assert.equal(raw, '{')
})

test('capture preserves prose, identifies its source and selects a repeated block without duplicating it', () => {
  const a = capture('Review later.🪐', 'E1')
  assert.match(a.text, /^Review later.🪐\n\n### \[E1\]/)
  assert.match(a.text, /Pixel \(318, 196\).*radius 5 px/)
  assert.match(a.text, /Net flux 15070 ADU/)
  const b = capture(a.text, 'E2')
  assert.equal(capture(b.text, 'E1').text, b.text)
  assert.equal(capture(b.text, 'E1').offset, a.offset)
  assert.equal(a.text.slice(a.offset, a.offset + a.length).endsWith('ADU'), true)
})

test('oversized capture cannot clip an existing notebook', () => {
  assert.throws(() => capture('x'.repeat(32760), 'E3'), /limit/)
})
