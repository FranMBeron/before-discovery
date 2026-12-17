import type { Arm, Limits } from '../model.ts'

export type { Arm } from '../model.ts'
export const arms: readonly Arm[] = ['A', 'B', 'C']
const stack = 'field_stack.v1'
export const capabilities = {
  A: { name: 'Base', stack: null, runtime: false },
  B: { name: 'Tools', stack, runtime: false },
  C: { name: 'Runtime', stack, runtime: true },
} as const

// Invented provider attempts. A row includes host activity since the previous
// attempt. This is an observer projection, never a dispatch or scoring API.
type Receipt = {
  input: number
  output: number
  cached: number
  reasoning: number
  wall: number
  cpu: number
  peakMiB: number
  dataMiB: number
  transient: boolean
}

function sample(input: number, output: number, wall: number, cpu: number,
                peakMiB: number, dataMiB: number, transient = false): Receipt {
  return {
    input, output, cached: Math.floor(input / 3), reasoning: Math.floor(output / 2),
    wall, cpu, peakMiB, dataMiB, transient,
  }
}

export const fixtures: Record<Arm, readonly (Receipt | null)[]> = {
  A: [
    sample(208, 102, 8, 5, 256, 12),
    sample(324, 96, 13, 9, 384, 16),
    sample(412, 128, 7, 3, 360, 24),
    sample(348, 84, 8, 6, 288, 12),
    sample(280, 64, 6, 4, 312, 8),
  ],
  B: [
    sample(230, 80, 7, 5, 256, 12),
    sample(352, 110, 12, 9, 408, 28),
    sample(402, 96, 9, 6, 360, 18),
    null,
  ],
  C: [
    sample(282, 108, 8, 4, 256, 12),
    sample(338, 122, 11, 6, 448, 28),
    sample(180, 32, 3, 2, 312, 1, true),
    sample(180, 136, 12, 7, 400, 16),
    sample(402, 118, 9, 5, 328, 14),
    sample(271, 82, 6, 3, 280, 6),
  ],
}

export const MiB = 2 ** 20
export const hold = { tokens: 576, cost: 4 } as const
const valid = (value: number) => Number.isSafeInteger(value) && value >= 0

// Mirror the offline Rust tariff. Cached and reasoning counters are subsets.
// The failed transient and its linked retry each have a receipt and a charge.
function charge(receipt: Receipt) {
  const { input, output, cached, reasoning, wall, cpu, peakMiB, dataMiB } = receipt
  const tokens = input + output
  if (![input, output, cached, reasoning, wall, cpu, peakMiB, dataMiB].every(valid)
      || !input || !output || cached > input || reasoning > output || tokens > hold.tokens
      || typeof receipt.transient !== 'boolean') {
    throw new Error('Invalid simulated usage')
  }
  return { ...receipt, tokens, cost: 1 + Math.ceil(tokens / 256) }
}

export function observe(receipts: readonly (Receipt | null)[]) {
  const observed: Limits = {
    tokens: 0, cost: 0, wall_seconds: 0, cpu_seconds: 0, gpu_seconds: 0,
    memory_bytes: 0, data_bytes: 0,
  }
  const attempts = Array.from(receipts, (receipt, index) => {
    const retryOf = receipts[index - 1]?.transient ? index : null
    if (retryOf && receipts[index - 2]?.transient) throw new Error('Retry limit reached')
    if (receipt === undefined) throw new Error('Missing attempt')
    if (receipt === null) {
      if (index !== receipts.length - 1) throw new Error('Unresolved attempt blocks dispatch')
      return { number: index + 1, retryOf, usage: null }
    }
    const usage = charge(receipt)
    observed.tokens += usage.tokens
    observed.cost += usage.cost
    observed.wall_seconds += usage.wall
    observed.cpu_seconds += usage.cpu
    observed.data_bytes += usage.dataMiB * MiB
    observed.memory_bytes = Math.max(observed.memory_bytes, usage.peakMiB * MiB)
    if (!Object.values(observed).every(valid)) throw new Error('Resource counter overflow')
    return { number: index + 1, retryOf, usage }
  })
  const pending = receipts.at(-1) === null
  return {
    attempts, observed, pending,
    totalTokens: pending ? null : observed.tokens,
    totalCost: pending ? null : observed.cost,
  }
}

export type Observation = ReturnType<typeof observe>

const resources: readonly [keyof Limits, string, string, number][] = [
  ['tokens', 'Tokens', '', 1],
  ['cost', 'Cost', ' units', 1],
  ['wall_seconds', 'Wall time', ' s', 1],
  ['cpu_seconds', 'CPU time', ' s', 1],
  ['gpu_seconds', 'GPU time', ' s', 1],
  ['memory_bytes', 'Peak RSS', ' MiB', MiB],
  ['data_bytes', 'Data', ' MiB', MiB],
]

export function budgetRows(usage: Limits, limits: Limits) {
  return resources.map(([key, label, unit, divisor]) => {
    const measured = usage[key]
    const ceiling = limits[key]
    return {
      key, label, unit, value: measured / divisor, cap: ceiling / divisor,
      over: measured > ceiling,
      // A CPU-only fixture has no GPU allocation. Avoid a fictitious ratio.
      percent: ceiling === 0 ? null : Math.min(100, 100 * measured / ceiling),
    }
  })
}
