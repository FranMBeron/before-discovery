// Construct a new wire object with only the fields used by the selected API.
export const routes = {
  arxiv: {label:'arXiv ID', hint:'YYMM.12345 or astro-ph/YYMM123', limit:40},
  title: {label:'Title words', hint:'Enter a short title phrase', limit:96},
  invitation: {label:'Invitation ID', hint:'Example.org/2026/-/Submission', limit:240},
  forum: {label:'Forum ID', hint:'ID from the forum URL', limit:64},
} as const
export type Mode = keyof typeof routes
export type Query = {kind:'arxiv'|'title',key:string} | {kind:'invitation'|'forum',key:string,token:string}
export type Page = {
  items:{id:string,title:string,detail:string,summary:string,due_ms:number|null}[]
  more:boolean
}

export function checkKey(mode:Mode, raw:string) {
  const key = raw.trim()
  if (!key || new TextEncoder().encode(key).length > routes[mode].limit) return false
  switch (mode) {
    case 'arxiv': return /^(?:\d{2}(0[1-9]|1[0-2])\.\d{4,5}|[a-z][a-z-]*\/\d{2}(0[1-9]|1[0-2])\d{3})(v[1-9]\d{0,3})?$/.test(key)
    case 'title': return key.length >= 2 && /^[\p{L}\p{N}. -]+$/u.test(key) && /[\p{L}\p{N}]/u.test(key)
    case 'forum': return /^[A-Za-z0-9_-]+$/.test(key)
    case 'invitation': return /^[\w.-]+(?:\/[\w.-]+)*\/-\/[\w.-]+$/.test(key)
      && !key.split('/').some(s => s==='.' || s==='..')
  }
}

export function queryFor(kind:Mode, raw:string, secret:string):Query {
  if (!checkKey(kind,raw)) throw new Error('Invalid lookup.')
  const key = raw.trim()
  if (kind==='arxiv' || kind==='title') return {kind,key}
  const token = secret.trim().replace(/^Bearer /i,'')
  if (!/^[a-zA-Z0-9._~+/=-]{16,8192}$/.test(token)) throw new Error('Use a valid access token, never a password.')
  return {kind,key,token}
}
