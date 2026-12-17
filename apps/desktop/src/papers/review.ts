// Local worksheets only. No requests, credentials or inferred venue permissions.
export const venues = {
  aas: {
    name:'AAS Journals', kind:'Journal review', field:'Journal', example:'The Astrophysical Journal',
    portal:'https://journals.aas.org/submission/',
    access:'Author portal · manual entry',
    checks:['Confirm journal and article type', 'Check author order, emails and affiliations', 'Review source, figures and publication charges'],
  },
  aa: {
    name:'Astronomy & Astrophysics', kind:'Journal review', field:'Article section', example:'Solar system',
    portal:'https://nestor.aanda.org/',
    access:'NESTOR · manual entry',
    checks:['Check section and article type', 'Review aims, methods, results and conclusions', 'Prepare the manuscript PDF for NESTOR'],
  },
  openreview: {
    name:'OpenReview', kind:'Venue review', field:'Submission invitation ID', example:'Example.org/2026/Conference/-/Submission',
    portal:'https://docs.openreview.net/getting-started/using-the-api',
    access:'API v2 · account and venue permissions required',
    checks:['Confirm the invitation, deadline and required fields', 'Inspect text, citations and PDF metadata for identifying details', 'Check who can read submissions and reviews'],
  },
  arxiv: {
    name:'arXiv', kind:'Preprint only', field:'Primary category', example:'astro-ph.EP',
    portal:'https://info.arxiv.org/help/submit/index.html',
    access:'Free metadata API · deposit requires approval',
    checks:['Check category and endorsement', 'Review license and public distribution rights', 'Prepare source and figures for the submission portal'],
  },
} as const

export type Venue = keyof typeof venues
export type Draft = {title:string, authors:string, abstract:string, destination:string, body:string}
export const empty: Draft = {title:'', authors:'', abstract:'', destination:'', body:''}
const bounds = {title:300, authors:2000, abstract:6000, destination:240, body:32768}

export function prepare(id: Venue, draft: Draft) {
  const venue = venues[id]
  const blind = id === 'openreview'
  const fields = {...draft}
  for (const key of Object.keys(bounds) as (keyof Draft)[]) {
    fields[key] = draft[key].trim()
    if (key === 'authors' && blind) continue
    if (!fields[key]) return {error:'Complete all visible fields to preview the export.'}
    if (draft[key].length > bounds[key] || /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]|[\ud800-\udfff]/u.test(draft[key])) {
      return {error:'Check ' + key + ' for unsupported text or excess length.'}
    }
  }
  const {title, authors, abstract, destination, body} = fields
  if (blind) {
    if (!/^[\w.-]+(?:\/[\w.-]+)*\/-\/[\w.-]+$/.test(destination) || destination.includes('..')) {
      return {error:'Use the venue invitation ID, including /-/.'}
    }
    if (/\S+@\S+\.\S+|\bORCID\b|\b\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b/i.test([title, abstract, body].join('\n'))) {
      return {error:'Remove emails and researcher IDs from the blind draft.'}
    }
  }
  if (id === 'arxiv' && !/^[a-z][a-z0-9-]*(?:\.[A-Z]{2})?$/.test(destination)) {
    return {error:'Use one category code, such as astro-ph.EP.'}
  }
  // Only map explicitly entered fields. A venue may require additional or different fields.
  const metadata = blind
    ? {invitation:destination, content:{title:{value:title}, abstract:{value:abstract}}}
    : {title, authors, abstract, [id === 'aas' ? 'journal' : id === 'aa' ? 'section' : 'primary_category']:destination}
  const text = JSON.stringify({
    schema:'bd.review.v1', venue:id, status:'local-draft', portal:venue.portal,
    metadata, manuscript:body, checklist:venue.checks,
  }, null, 2) + '\n'
  if (new TextEncoder().encode(text).length > 192 * 1024) return {error:'Shorten the export to 192 KiB.'}
  return {text}
}
