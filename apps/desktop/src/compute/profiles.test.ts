import { strict as assert } from 'node:assert'
import { test } from 'node:test'
import type { Profile } from '../model.ts'
import { draftOf, parseDraft, profilesValid, replaceProfile, checkCapacity } from './profiles.ts'

const profiles: Profile[] = [
  { kind: 'local', label: 'Local Mac', cores: 8, memory: 16 },
  { kind: 'vps', label: 'Remote Lab', cores: 4, memory: 8 },
  { kind: 'tailscale', label: 'Mesh Lab', cores: 4, memory: 8 },
]
const draft = draftOf(profiles[0])

test('all slots round trip with only the four allowed properties', () => {
  assert.ok(profilesValid(JSON.parse(JSON.stringify(profiles))))
  for (const profile of profiles) {
    assert.deepEqual(parseDraft(profile.kind, draftOf(profile)), { profile })
  }
  assert.deepEqual(parseDraft('vps', { ...draft, injected: 'ignore' } as typeof draft),
    { profile: { ...profiles[0], kind: 'vps' } })
})

test('accepts boundary values in canonical form', () => {
  for (const [label, cores, memory] of [['1', '1', '1'], ['x'.repeat(32), '64', '256']]) {
    assert.deepEqual(parseDraft('local', { label, cores, memory }), {
      profile: { kind: 'local', label, cores: Number(cores), memory: Number(memory) },
    })
  }
})

test('rejects addresses, credential syntax, leading hyphens, whitespace and control characters', () => {
  for (const label of [
    '', ' ', ' Lab', 'Lab ', 'Lab\n', 'Lab\r', 'Lab\0', 'Lab\t1', '-Lab', 'α', 'x'.repeat(33),
    'https://host.invalid', '10.0.0.1', 'user@node', 'name:value', 'key=abc', '../host', 'x;cmd',
  ]) {
    const parsed = parseDraft('local', { ...draft, label })
    assert.ok(parsed.errors?.label, JSON.stringify(label))
    assert.equal(parsed.profile, undefined)
  }
})

test('numeric fields reject coercion, fractions, signs and overflow', () => {
  for (const value of ['', ' 1', '1 ', '0', '01', '+4', '1.5', '-1', '2e1', '0x2', 'NaN', 'Infinity', '9'.repeat(80)]) {
    const parsed = parseDraft('local', { label: '', cores: value, memory: value })
    assert.ok(parsed.errors?.cores && parsed.errors.memory && parsed.errors.label, JSON.stringify(value))
  }
  assert.ok(parseDraft('local', { ...draft, cores: '65' }).errors?.cores)
  assert.ok(parseDraft('local', { ...draft, memory: '257' }).errors?.memory)
})

test('corrupt, expanded or reordered state cannot be edited or persisted', () => {
  const [local, vps, mesh] = profiles
  const variants = [
    null, {}, [], [local, vps], [vps, local, mesh], [local, vps, vps], [...profiles, mesh], Array(3),
    ...[null, 1, {}, { ...local, kind: 'other' }, { ...local, cores: '8' },
      { ...local, memory: 1.5 }, { ...local, cores: Infinity }, { ...local, label: 7 },
      { ...local, endpoint: 'invalid' }, { ...local, memory: 0 }].map(first => [first, vps, mesh]),
  ]
  for (const value of variants) {
    assert.equal(profilesValid(value), false)
    assert.throws(() => replaceProfile(value as Profile[], local))
  }
})

test('saving updates one slot atomically without mutating its source', () => {
  const next = { ...profiles[1], label: 'Fixture-02', cores: 11 }
  const updated = replaceProfile(profiles, next)
  assert.deepEqual(updated, [profiles[0], next, profiles[2]])
  assert.equal(profiles[1].cores, 4)
  assert.throws(() => replaceProfile(profiles, { ...next, memory: -1 }))
  assert.throws(() => replaceProfile(profiles, { ...next, kind: 'other' } as unknown as Profile))
})

test('forged kinds and inherited fields cannot cross the profile boundary', () => {
  assert.throws(() => parseDraft('ssh' as Profile['kind'], draft))
  const profile = Object.assign(Object.create({ memory: 16 }), {
    kind: 'local', label: 'Local Mac', cores: 8, endpoint: 'unexpected',
  })
  assert.equal(profilesValid([profile, ...profiles.slice(1)]), false)
  assert.throws(() => replaceProfile(profiles, profile))
})

test('capacity depends on the selected workload and declared profile only', () => {
  assert.deepEqual(checkCapacity(profiles[0], 'stack'), { cores: 0, memory: 0, fits: true })
  assert.deepEqual(checkCapacity(profiles[1], 'preview'), { cores: 2, memory: 4, fits: true })
  assert.deepEqual(checkCapacity(profiles[2], 'stack'), { cores: -4, memory: -8, fits: false })
  assert.deepEqual(checkCapacity({ ...profiles[2], cores: 10 }, 'stack'), { cores: 2, memory: -8, fits: false })
  assert.deepEqual(checkCapacity({ ...profiles[2], memory: 20 }, 'stack'), { cores: -4, memory: 4, fits: false })
})
