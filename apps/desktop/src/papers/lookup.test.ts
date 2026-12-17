import test from 'node:test'
import assert from 'node:assert/strict'
import { checkKey, queryFor } from './lookup.ts'

test('arXiv always omits a stale OpenReview token', () => {
  for (const kind of ['arxiv','title'] as const) {
    const key = kind === 'arxiv' ? '9912.99999v2' : 'Example words'
    assert.deepEqual(queryFor(kind,' '+key+' ','fake-fixture-token'), {kind,key})
  }
})
test('rejects query syntax and mismatched identifiers', () => {
  for (const value of ['9913.99999','9912.99999v0','9999/1','http://example.org']) {
    assert.ok(!checkKey('arxiv',value))
  }
  assert.ok(!checkKey('invitation','../-/Submission'))
  assert.ok(checkKey('arxiv','astro-ph/9912999v2'))
  assert.ok(!checkKey('arxiv','astro-ph/9913999'))
  assert.ok(!checkKey('forum','abc&other=1'))
  assert.ok(!checkKey('title','anything&all=everything'))
  assert.ok(!checkKey('title','🪐'))
  assert.ok(!checkKey('title','é'.repeat(49)))
  assert.ok(checkKey('title','Ficción ejemplo'))
})
test('only explicit OpenReview request accepts a single bearer token', () => {
  const key='Example.org/2026/-/Submission'
  assert.deepEqual(queryFor('invitation',key,'Bearer fake-fixture-token'),
    {kind:'invitation',key,token:'fake-fixture-token'})
  for(const bad of ['','bad','fake-fixture-token\nother']) {
    assert.throws(()=>queryFor('forum','Fiction',bad))
  }
})
