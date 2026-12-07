// Thin client for the FastAPI backend (proxied under /api by Vite).

async function call(path, { method = 'GET', body, form } = {}) {
  const init = { method }
  if (form) init.body = form
  else if (body !== undefined) {
    init.headers = { 'content-type': 'application/json' }
    init.body = JSON.stringify(body)
  }
  const res = await fetch(`/api${path}`, init)
  if (!res.ok) {
    let detail = res.statusText
    try { detail = (await res.json()).detail ?? detail } catch { /* not JSON */ }
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
  }
  return res.json()
}

export const api = {
  status: () => call('/status'),
  engines: () => call('/engines'),
  showcases: () => call('/showcases'),
  sources: (n = 60000) => call(`/sky/sources?n=${n}`),
  targets: () => call('/sky/targets'),
  regions: () => call('/sky/regions'),
  compare: (sql, key, repeats = 3) => call('/compare', { method: 'POST', body: { sql, key, repeats } }),
  overlay: (sql) => call('/overlay', { method: 'POST', body: { adql: sql } }),
  translate: (adql) => call('/translate', { method: 'POST', body: { adql } }),
  generate: (sources, regions, seed) => call('/load/generate', { method: 'POST', body: { sources, regions, seed } }),
  uploadCatalogue: (file) => { const f = new FormData(); f.append('file', file); return call('/load/catalogue', { method: 'POST', form: f }) },
  uploadRegions: (file) => { const f = new FormData(); f.append('file', file); return call('/load/regions', { method: 'POST', form: f }) },
}

// Engine colours and labels, shared by the sky view and the panels.
export const ENGINE_STYLE = {
  // skycell's results in magenta: the UI accent (teal) and the search region (blue) stay apart from them.
  skycell: { label: 'skycell', color: '#f25cff' },
  pgsphere: { label: 'pgSphere', color: '#7aa2ff' },
  pgsphere_pieces: { label: 'pgSphere · pieces', color: '#b48cff' },
  q3c: { label: 'Q3C', color: '#ffb454' },
  legacy: { label: 'pgSphere + Q3C', color: '#ff86c8' },
}

export const DIFF = { extra: '#ff5468', missing: '#ffd166' }
// The query's search region: its own blue, apart from the engines' result colours.
export const REGION = { line: '#38a3ff', fill: 'rgba(56,163,255,0.16)', swatch: 'rgba(56,163,255,0.4)' }

export const cone = (ra, dec, r) => call(`/sky/cone?ra=${ra}&dec=${dec}&r=${r}`)
