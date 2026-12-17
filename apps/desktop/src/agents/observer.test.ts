import assert from 'node:assert/strict'
import test from 'node:test'
import { arms, budgetRows, capabilities, fixtures, hold, MiB, observe } from './observer.ts'

const limits = {
  tokens: 10000, cost: 100, wall_seconds: 120, cpu_seconds: 120, gpu_seconds: 0,
  memory_bytes: 1024 * MiB, data_bytes: 256 * MiB,
}

test('common limits, identical B/C tool version and C-only runtime', () => {
  assert.deepEqual(arms.map(a => capabilities[a].stack), [null, 'field_stack.v1', 'field_stack.v1'])
  assert.deepEqual(arms.map(a => capabilities[a].runtime), [false, false, true])
  for (const arm of arms) {
    const rows = budgetRows(observe(fixtures[arm]).observed, limits)
    assert.deepEqual(rows.map(r => r.cap), [10000, 100, 120, 120, 0, 1024, 256])
    assert.ok(rows.every(r => !r.over))
  }
})

test('cached and reasoning tokens are subsets and memory is a peak', () => {
  const a = observe(fixtures.A)
  assert.equal(a.totalTokens, 2046)
  assert.equal(a.totalCost, 16)
  assert.equal(a.observed.memory_bytes, 384 * MiB)
  assert.equal(a.observed.data_bytes, 72 * MiB)
  assert.equal(a.attempts[0]!.usage!.tokens, 310)
})

test('unknown receipt holds budget, retains subtotals and blocks additional attempts', () => {
  const b = observe(fixtures.B)
  assert.equal(b.pending, true)
  assert.equal(b.totalTokens, null)
  assert.equal(b.totalCost, null)
  assert.equal(b.observed.tokens, 1270)
  assert.equal(b.observed.cost, 9)
  assert.deepEqual(hold, { tokens: 576, cost: 4 })
  assert.throws(() => observe([...fixtures.B, ...fixtures.C]), /blocks dispatch/)
})

test('transient and retry are both billed and replay does not add charges', () => {
  const c = observe(fixtures.C)
  assert.equal(c.attempts[2]!.usage!.transient, true)
  assert.equal(c.attempts[3]!.retryOf, 3)
  assert.equal(c.attempts[3]!.usage!.input, c.attempts[2]!.usage!.input)
  assert.equal(c.attempts[4]!.retryOf, null)
  assert.equal(c.totalCost, 18)
  assert.deepEqual(c, observe(fixtures.C))
})

test('invalid subsets, non-finite, negative and over-reservation counts fail closed', () => {
  const first = fixtures.A[0]!
  for (const delta of [
    { cached: first.input + 1 }, { reasoning: first.output + 1 }, { input: Infinity },
    { output: -1 }, { cpu: NaN }, { input: hold.tokens }, { dataMiB: 0.1 },
  ]) {
    assert.throws(() => observe([{ ...first, ...delta }]), /Invalid simulated usage/)
  }
})

test('zero GPU limit has no percentage and overruns preserve measured values', () => {
  const { observed } = observe(fixtures.A)
  const rows = budgetRows({ ...observed, gpu_seconds: 1 }, { ...limits, tokens: 1000 })
  const gpu = rows.find(r => r.key === 'gpu_seconds')!
  const tokens = rows.find(r => r.key === 'tokens')!
  assert.equal(gpu.percent, null)
  assert.equal(gpu.over, true)
  assert.equal(tokens.value, 2046)
  assert.equal(tokens.percent, 100)
  assert.equal(tokens.over, true)
})

test('a second transient still incurs cost but cannot authorize a second retry', () => {
  const transient = fixtures.C[2]!
  const twice = [transient, transient]
  assert.equal(observe(twice).totalCost, 4)
  assert.throws(() => observe([...twice, fixtures.C[3]!]), /Retry limit/)
  assert.throws(() => observe([{ ...transient, transient: 1 as unknown as boolean }]), /Invalid/)
})

test('unsafe byte conversions, aggregate overflow and sparse attempts are rejected', () => {
  const first = fixtures.A[0]!
  const large = { ...first, dataMiB: 2 ** 32 }
  assert.throws(() => observe([{ ...first, peakMiB: 2 ** 33 }]), /overflow/)
  assert.throws(() => observe([large, large]), /overflow/)
  assert.throws(() => observe(new Array(1)), /Missing attempt/)
})
