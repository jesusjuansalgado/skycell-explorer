import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, cone as fetchCone, ENGINE_STYLE, REGION } from './api'
import SkyView from './components/SkyView'
import ShowcaseList from './components/ShowcaseList'
import QueryPanel from './components/QueryPanel'
import ResultsPanel from './components/ResultsPanel'
import LoadDialog from './components/LoadDialog'

const FREE_ADQL = `-- Free ADQL: translated for skycell and for the pgSphere + Q3C pair, then run on both.
SELECT TOP 2000 id, ra, dec, mag FROM sources
WHERE 1 = CONTAINS(POINT('ICRS', ra, dec),
  REGION('DIFFERENCE ICRS (CIRCLE 83.95 -5.4 0.5 UNION (CIRCLE 83.8 -5.3 0.1 CIRCLE 84.1 -5.5 0.12))'))
  AND mag < 19`

const LAYERS = [
  ['catalogue', 'Catalogue'], ['targets', 'Targets'], ['footprints', 'Footprints'],
  ['hulls', 'pgSphere hulls'], ['constraint', 'Query region'], ['results', 'Results'],
]

const fmtInt = (n) => (n ?? 0).toLocaleString('en-US')

export default function App() {
  const [status, setStatus] = useState(null)
  const [showcases, setShowcases] = useState([])
  const [sources, setSources] = useState(null)
  const [targets, setTargets] = useState(null)
  const [regions, setRegions] = useState([])
  const [coneSources, setConeSources] = useState(null)
  const [selected, setSelected] = useState(null)
  const [sqls, setSqls] = useState({})
  const [notes, setNotes] = useState({})
  const [results, setResults] = useState({})
  const [running, setRunning] = useState(false)
  const [error, setError] = useState(null)
  const [overlay, setOverlay] = useState(null)
  const [displayEngine, setDisplayEngine] = useState('skycell')
  const [focus, setFocus] = useState([266.4, -29.0, 100])
  const [mode, setMode] = useState('globe')
  const [layers, setLayers] = useState({ catalogue: true, targets: false, footprints: true, hulls: false, constraint: true, results: true })
  const [adql, setAdql] = useState(FREE_ADQL)
  const [loadOpen, setLoadOpen] = useState(false)

  const loadData = useCallback(async () => {
    const st = await api.status()
    setStatus(st)
    if (!st.sources) { setLoadOpen(true); return }
    const [sc, src, tg, rg] = await Promise.all([api.showcases(), api.sources(), api.targets(), api.regions()])
    setShowcases(sc); setSources(src); setTargets(tg); setRegions(rg)
  }, [])
  useEffect(() => { loadData().catch((e) => setError(e.message)) }, [loadData])

  const current = useMemo(() => showcases.find((s) => s.id === selected), [showcases, selected])

  const run = useCallback(async (sqlMap, key, overlaySql, repeats) => {
    setRunning(true); setError(null)
    try {
      const todo = Object.fromEntries(Object.entries(sqlMap).filter(([, v]) => v))
      const [res, ov] = await Promise.all([api.compare(todo, key, repeats), overlaySql ? api.overlay(overlaySql) : null])
      setResults(res)
      if (ov) setOverlay(ov)
    } catch (e) { setError(e.message) } finally { setRunning(false) }
  }, [])

  const selectShowcase = useCallback((s) => {
    setSelected(s.id)
    setSqls(s.sql); setNotes(s.notes || {}); setResults({}); setOverlay(null)
    setDisplayEngine('skycell')
    if (s.focus) setFocus([...s.focus])
    const stored = s.category.startsWith('Stored')
    setLayers((l) => ({ ...l, targets: s.id === 'xmatch', hulls: stored, footprints: stored || l.footprints }))
    run(s.sql, s.key, s.sql.skycell, s.repeats)
  }, [run])

  const selectFree = useCallback(() => {
    setSelected('free'); setResults({}); setOverlay(null); setNotes({}); setDisplayEngine('skycell')
    setSqls({ skycell: '', legacy: '' })
  }, [])

  const runFree = useCallback(async () => {
    setError(null)
    try {
      const tr = await api.translate(adql)
      const map = { skycell: tr.skycell.sql || null, legacy: tr.legacy.sql || null }
      setSqls(map)
      setNotes({ skycell: tr.skycell.error, legacy: tr.legacy.error })
      await run(map, null, adql)
    } catch (e) { setError(e.message) }
  }, [adql, run])

  const runCurrent = useCallback(() => {
    if (selected === 'free') return run(sqls, null, adql)
    return run(sqls, current?.key, sqls.skycell || Object.values(sqls).find(Boolean), current?.repeats)
  }, [selected, sqls, current, adql, run])

  // Dense catalogue for small fields: fetched with a skycell cone as the view settles.
  const coneReq = useRef(0)
  const onView = useCallback((v) => {
    if (v.fov >= 6) return
    // the window's corners, not just its shorter half-width (v.aspect = half-diagonal / half-short-side)
    const r = Math.min(6, v.fov * (v.aspect || 1.8) * 1.05)
    if (coneSources) {
      const d = Math.hypot((v.ra - coneSources.ra) * Math.cos(v.dec * Math.PI / 180), v.dec - coneSources.dec)
      if (d + v.fov * (v.aspect || 1.8) <= coneSources.r && coneSources.r < v.fov * 6) return
    }
    const id = ++coneReq.current
    fetchCone(v.ra.toFixed(5), v.dec.toFixed(5), r.toFixed(5)).then((c) => { if (id === coneReq.current) setConeSources(c) })
  }, [coneSources])

  // ---------------------------------------------------------------- what the sky shows
  const base = results.skycell && !results.skycell.error ? results.skycell : null
  const shown = results[displayEngine] && !results[displayEngine].error ? results[displayEngine] : null
  const skyResult = shown?.points ? { points: shown.points, color: ENGINE_STYLE[displayEngine]?.color } : null

  const { diff, regionMarks, agreement } = useMemo(() => {
    const agreement = {}
    if (!base?.keys) return { diff: null, regionMarks: null, agreement }
    const baseSet = new Set(base.keys)
    for (const [eng, r] of Object.entries(results)) {
      if (!r || r.error || !r.keys || eng === 'skycell') continue
      const s = new Set(r.keys)
      let extra = 0, missing = 0
      for (const k of s) if (!baseSet.has(k)) extra++
      for (const k of baseSet) if (!s.has(k)) missing++
      // Same keys can still carry different values (an AREA, say): compare shared numeric columns.
      let differ = 0
      const ki = (res) => res.columns.indexOf(base.key)
      const byKey = new Map(base.rows.map((row) => [row[ki(base)], row]))
      const shared = r.columns.filter((c) => c !== base.key && base.columns.includes(c))
      for (const row of r.rows) {
        const b = byKey.get(row[ki(r)])
        if (!b) continue
        if (shared.some((c) => {
          const x = row[r.columns.indexOf(c)], y = b[base.columns.indexOf(c)]
          return typeof x === 'number' && typeof y === 'number' && Math.abs(x - y) > 1e-3 * Math.max(Math.abs(x), Math.abs(y), 1e-9)
        })) differ++
      }
      agreement[eng] = { extra, missing, differ, column: shared.find((c) => typeof r.rows[0]?.[r.columns.indexOf(c)] === 'number') }
    }
    let diff = null, regionMarks = null
    if (base.key === 'obs_id') {
      regionMarks = {}
      const other = shown?.keys ? new Set(shown.keys) : baseSet
      for (const k of baseSet) regionMarks[k] = other.has(k) ? 'match' : 'missing'
      for (const k of other) if (!baseSet.has(k)) regionMarks[k] = 'extra'
    } else if (shown && displayEngine !== 'skycell' && shown.keys && shown.points) {
      const s = new Set(shown.keys)
      const pick = (r, keep) => r.points.filter((_, i) => keep(r.keys[i]))
      diff = { extra: pick(shown, (k) => !baseSet.has(k)), missing: base.points ? pick(base, (k) => !s.has(k)) : [] }
    }
    return { diff, regionMarks, agreement }
  }, [results, base, shown, displayEngine])

  const idx = status?.index_bytes || {}
  const mb = (b) => b ? `${(b / 1048576).toFixed(0)} MB` : '—'

  return (
    <div className="app">
      <header>
        <div className="brand"><span className="logo">◎</span> skycell <b>explorer</b>
          <span className="tag">one HEALPix B-tree vs pgSphere &amp; Q3C</span></div>
        <div className="stats">
          <span>{fmtInt(status?.sources)} sources</span>
          <span>{fmtInt(status?.targets)} targets</span>
          <span>{fmtInt(status?.regions)} footprints</span>
          <span title="Index sizes on the catalogue">index: <i style={{ color: ENGINE_STYLE.skycell.color }}>skycell {mb(idx['sc.sources_cell_idx'])}</i> · <i style={{ color: ENGINE_STYLE.pgsphere.color }}>pgSphere {mb(idx['legacy.sources_pos_idx'])}</i> · <i style={{ color: ENGINE_STYLE.q3c.color }}>Q3C {mb(idx['legacy.sources_q3c_idx'])}</i></span>
          <button onClick={() => setLoadOpen(true)}>Load data…</button>
        </div>
      </header>

      <main>
        <ShowcaseList showcases={showcases} selected={selected} onSelect={selectShowcase} onFree={selectFree} />

        <section className="centre">
          <div className="sky-wrap">
            <SkyView sources={sources} targets={targets} regions={regions} coneSources={coneSources}
              overlay={overlay} result={skyResult} diff={diff} regionMarks={regionMarks}
              focus={focus} layers={layers} mode={mode} onView={onView} />
            <div className="toolbar">
              <div className="seg">
                <button className={mode === 'globe' ? 'on' : ''} onClick={() => setMode('globe')}>Globe</button>
                <button className={mode === 'allsky' ? 'on' : ''} onClick={() => setMode('allsky')}>All-sky</button>
              </div>
              {LAYERS.map(([k, label]) => (
                <label key={k} className={`chk ${layers[k] ? 'on' : ''}`}>
                  <input type="checkbox" checked={layers[k]} onChange={() => setLayers((l) => ({ ...l, [k]: !l[k] }))} />{label}
                </label>
              ))}
              <button onClick={() => setFocus([266.4, -29.0, 100])}>Whole sky</button>
            </div>
            <Legend displayEngine={displayEngine} hasDiff={!!diff || !!regionMarks} />
          </div>
          <ResultsPanel results={results} sqls={sqls} notes={notes} agreement={agreement}
            displayEngine={displayEngine} setDisplayEngine={setDisplayEngine} running={running}
            keyName={base?.key} />
        </section>

        <QueryPanel showcase={current} selected={selected} sqls={sqls} setSqls={setSqls} notes={notes}
          adql={adql} setAdql={setAdql} onRun={runCurrent} onRunFree={runFree} running={running} error={error} />
      </main>

      {loadOpen && <LoadDialog status={status} onClose={() => setLoadOpen(false)}
        onLoaded={async () => { setResults({}); setOverlay(null); setConeSources(null); await loadData() }} />}
    </div>
  )
}

function Legend({ displayEngine, hasDiff }) {
  const col = ENGINE_STYLE[displayEngine]?.color
  return (
    <div className="legend">
      <div><i className="sw" style={{ background: col }} /> {ENGINE_STYLE[displayEngine]?.label} result</div>
      <div><i className="sw" style={{ background: REGION.swatch, border: `1px solid ${REGION.line}` }} /> query region (exact, as skycell MOC cells)</div>
      <div><i className="sw dash" style={{ borderColor: '#ff6b81' }} /> subtracted (mask / hole)</div>
      {hasDiff && <>
        <div><i className="sw" style={{ background: '#ff5468' }} /> returned, but not by skycell</div>
        <div><i className="sw ring" style={{ borderColor: '#ffd166' }} /> skycell returned, this engine missed</div>
      </>}
    </div>
  )
}
