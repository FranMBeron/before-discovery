import test from 'node:test'
import assert from 'node:assert/strict'
import { prepare, venues, type Venue } from './review.ts'

const draft = {title:'Fiction 🪐', authors:'Example Name', abstract:'Synthetic only', body:'<script>fixture</script>', destination:'Test'}
const invite = 'Example.org/2026/Conference/-/Submission'
for (const id of Object.keys(venues) as Venue[]) {
  test(id + ' only includes expected worksheet fields', () => {
    const data = {...draft, destination:venues[id].example, token:'secret'}
    const output = prepare(id, data).text!
    assert.equal(output,prepare(id,data).text)
    const doc = JSON.parse(output)
    assert.equal(doc.venue,id)
    assert.equal(doc.manuscript,draft.body)
    assert.ok(!output.includes('secret'))
    assert.equal(doc.status,'local-draft')
    assert.match(doc.portal,/^https:\/\//)
    if (id === 'openreview') {
      assert.ok(!output.includes(draft.authors))
      assert.deepEqual(doc.metadata,{invitation:invite,content:{title:{value:draft.title},abstract:{value:draft.abstract}}})
    } else {
      assert.equal(doc.metadata.authors,draft.authors)
      assert.equal(doc.metadata[{aas:'journal',aa:'section',arxiv:'primary_category'}[id]],data.destination)
    }
  })
}
test('rejects malformed identifiers and common identity leaks', () => {
  for (const body of ['x@example.org','0000-0000-0000-000X','ORCID']) {
    assert.ok(prepare('openreview',{...draft,destination:invite,body}).error)
  }
  assert.ok(prepare('openreview',draft).error)
  assert.ok(prepare('arxiv',{...draft,destination:'https://example.org'}).error)
})
test('requires complete bounded text, including after JSON encoding', () => {
  for (const body of [' ', 'a\0b','\ud800','x'.repeat(32769)]) assert.ok(prepare('aas',{...draft,body}).error)
  assert.ok(prepare('aa',{...draft,authors:' '}).error)
  assert.ok(prepare('openreview',{...draft,authors:'',destination:invite}).text)
})
