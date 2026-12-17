import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  eventFor, historyLimit, pending, promptLimit, replyFor, retryable,
  timeline, transition, type Turn
} from './script.ts'
import { points } from '../model.ts'

const request = { type: 'send', text: 'Inspect marker', point: 'E2' } as const
const tick = { type: 'tick', id: 1 } as const
const cancel = { type: 'cancel', id: 1 } as const
const retry = { type: 'retry', id: 1 } as const

test('send trims text, rejects blank or oversized input and serializes attempts', () => {
  const empty: Turn[] = []
  for (const text of ['  \n ', 'a'.repeat(promptLimit + 1)]) {
    assert.equal(transition(empty, { ...request, text }), empty)
  }
  const sent = transition(empty, { ...request, text: '  A  ' })
  assert.equal(sent[0].text, 'A')
  assert.ok(pending(sent[0]))
  assert.equal(transition(sent, request), sent)
  assert.equal(transition(sent, retry), sent)
  assert.equal(transition(sent, { ...tick, id: 9 }), sent)
})

test('scripts progress once to completion and terminal messages cannot be changed', () => {
  const sent = transition([], request)
  const checking = transition(sent, tick)
  const ready = transition(checking, tick)
  assert.equal(sent[0].phase, 'reading')
  assert.equal(checking[0].phase, 'checking')
  assert.equal(ready[0].phase, 'ready')
  for (const action of [tick, retry, cancel]) assert.equal(transition(ready, action), ready)
})

test('late callbacks after cancellation or retry never change another attempt', () => {
  const sent = transition([], request)
  for (const turns of [sent, transition(sent, tick)]) {
    const stopped = transition(turns, cancel)
    assert.equal(stopped[0].phase, 'cancelled')
    assert.equal(transition(stopped, tick), stopped)
    const resumed = transition(stopped, retry)
    for (const action of [tick, retry, cancel]) assert.equal(transition(resumed, action), resumed)
    const stoppedAgain = transition(resumed, { ...cancel, id: 2 })
    assert.ok(!retryable(stoppedAgain[1]))
    assert.equal(transition(stoppedAgain, { ...retry, id: 2 }), stoppedAgain)
  }
})

test('fault persists in history and retry preserves context without repeating fault', () => {
  const sent = transition([], { ...request, fault: true })
  const failed = transition(transition(sent, tick), tick)
  assert.equal(failed[0].phase, 'failed')
  assert.match(eventFor(failed[0]).text, /failed/)
  assert.equal(transition(failed, tick), failed)
  const retried = transition(failed, retry)
  const step = { ...tick, id: 2 }
  const complete = transition(transition(retried, step), step)
  assert.deepEqual(complete[0], failed[0])
  assert.deepEqual(complete[1], {
    id: 2, retryOf: 1, point: request.point, text: request.text, phase: 'ready', fault: false
  })
  assert.match(eventFor(retried[1]).text, /Retry of #1/)
})

test('fixed replies cite the selected generated coordinates, including control', () => {
  for (const point of points) {
    const [turn] = transition([], { ...request, point: point.id })
    const reply = replyFor(turn)
    assert.ok(reply.body.includes('(' + point.x + ', ' + point.y + ')'))
    assert.equal(reply.links[0].point, point.id)
    const comparison = replyFor({ ...turn, text: 'compare' })
    assert.notEqual(comparison.links[0].point, comparison.links[1].point)
    const other = points.find(p => p.id === comparison.links[1].point)!
    assert.ok(comparison.body.includes(Math.hypot(point.x - other.x, point.y - other.y).toFixed(1)))
  }
})

test('links are allowlisted and prompts remain absent from workspace events', () => {
  for (const [text, view] of [
    ['budget', 'agents'], ['trace', 'graph'], ['profile', 'compute'],
    ['write a note', 'files'], ['<script>run()</script>', 'viewer']
  ]) {
    const [turn] = transition([], { ...request, text })
    const event = eventFor(turn)
    assert.equal(event.view, view)
    assert.equal(event.point, 'E2')
    assert.equal(event.text.includes(text), false)
    assert.equal(replyFor(turn).body.includes('<script>'), false)
  }
})

test('timeline filters point names, views and event text without modifying the source', () => {
  const event = eventFor(transition([], request)[0])
  const events = [{ ...event, id: 1 }, { ...event, id: 2, point: 'E1' as const }]
  assert.deepEqual(timeline(events, ' Reference '), [events[0]])
  assert.deepEqual(timeline(events, 'E1'), [events[1]])
  assert.deepEqual(timeline(events, 'VIEWER'), [events[1], events[0]])
  assert.equal(timeline(events, 'lookup').length, 2)
  assert.deepEqual(timeline(events, 'unknown'), [])
  assert.equal(events[0].id, 1)
})

test('history is bounded and ids never repeat after pruning', () => {
  let history: Turn[] = []
  for (let id = 1; id <= historyLimit + 3; id++) {
    history = transition(transition(history, request), { ...cancel, id })
  }
  assert.equal(history.length, historyLimit)
  assert.equal(history[0].id, 4)
  assert.equal(history.at(-1)?.id, historyLimit + 3)
})

test('explicit ids override the selection, while one comparison target uses selection as anchor', () => {
  const ask = (text: string) => transition([], { ...request, text, point: 'E1' })[0]
  assert.equal(eventFor(ask('Explain e2')).point, 'E2')
  assert.match(replyFor(ask('explain reference')).body, /172, 124/)
  for (const [text, expected] of [
    ['Compare E1 and E2', ['E1', 'E2']],
    ['Compare E2 and E3', ['E2', 'E3']],
    ['Compare with reference', ['E1', 'E2']],
    ['Compare with control', ['E1', 'E3']]
  ] as const) {
    assert.deepEqual(replyFor(ask(text)).links.map(link => link.point), expected)
  }
  assert.match(replyFor(ask('Explain E99')).body, /only contains/)
  assert.match(replyFor(ask('Compare E1 E2 E3')).body, /Pick two/)
})

test('budget comparisons open the arm inspector and visible view labels are searchable', () => {
  const [turn] = transition([], { ...request, text: 'Compare arm budgets' })
  assert.equal(eventFor(turn).view, 'agents')
  const file = { ...eventFor(turn), id: 4, view: 'files' as const }
  assert.deepEqual(timeline([file], 'Notebook'), [file])
})

test('measurements and comparisons reuse the viewer’s synthetic aperture values', async () => {
  const { readout } = await import('../viewer/field.ts')
  for (const point of points) {
    const [turn] = transition([], { ...request, point: point.id, text: 'measure aperture' })
    const { net, peak, background } = readout(point)
    const answer = replyFor(turn).body
    assert.ok(answer.includes(peak + ' ADU'))
    assert.ok(answer.includes(background + ' ADU'))
    assert.ok(answer.includes(net.toLocaleString('en-US') + ' ADU'))
    assert.ok(replyFor({ ...turn, text: 'compare' }).body.includes(net.toLocaleString('en-US')))
  }
})
