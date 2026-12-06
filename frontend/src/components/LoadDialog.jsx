import { useState } from 'react'
import { api } from '../api'

// Load a catalogue and footprints: synthetic, or uploaded files.
export default function LoadDialog({ status, onClose, onLoaded }) {
  const [n, setN] = useState(1_000_000)
  const [nreg, setNreg] = useState(2000)
  const [busy, setBusy] = useState(null)
  const [log, setLog] = useState([])
  const say = (m) => setLog((l) => [...l, m])

  const act = async (label, fn) => {
    setBusy(label)
    try { const r = await fn(); say(`✓ ${label}: ${JSON.stringify(r)}`); await onLoaded() } catch (e) { say(`✗ ${label}: ${e.message}`) } finally { setBusy(null) }
  }

  return (
    <div className="modal-bg" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h2>Load data</h2>
        <p className="muted small">Everything is loaded twice: into <code>sc.*</code>, indexed by skycell, and into <code>legacy.*</code>, indexed by pgSphere (GiST on <code>spoint</code>) and Q3C (B-tree on <code>q3c_ang2ipix</code>). Footprints are kept exact as <code>skyregion</code> for skycell, and as convex hulls plus per-detector rows for pgSphere.</p>
        {status && <p className="small">Now loaded: {status.sources?.toLocaleString()} sources, {status.targets?.toLocaleString()} targets, {status.regions?.toLocaleString()} footprints.</p>}

        <section>
          <h3>Synthetic sky</h3>
          <p className="small muted">A Galactic plane, deep fields and random clusters, plus footprints of twelve kinds (beams, rotated detectors, CCDs with gaps, eight-detector cameras, coronagraphs, annuli, mosaics, masked tiles, vignetted fields, MOCs) and the "hero" footprints the showcase queries use.</p>
          <div className="row">
            <label>Sources <select value={n} onChange={(e) => setN(+e.target.value)}>
              {[200_000, 1_000_000, 3_000_000, 5_000_000].map((v) => <option key={v} value={v}>{v.toLocaleString()}</option>)}
            </select></label>
            <label>Footprints <select value={nreg} onChange={(e) => setNreg(+e.target.value)}>
              {[500, 2000, 10000].map((v) => <option key={v} value={v}>{v.toLocaleString()}</option>)}
            </select></label>
            <button className="primary" disabled={!!busy} onClick={() => act('generate', () => api.generate(n, nreg, 42))}>Generate</button>
          </div>
        </section>

        <section>
          <h3>Your catalogue (CSV)</h3>
          <p className="small muted">Columns <code>ra</code>, <code>dec</code> in ICRS degrees (also <code>raj2000/dej2000</code>); optional <code>id</code>/<code>source_id</code> and <code>mag</code>. Replaces the sources; a targets table is drawn from it.</p>
          <input type="file" accept=".csv,text/csv" disabled={!!busy} onChange={(e) => e.target.files[0] && act('catalogue', () => api.uploadCatalogue(e.target.files[0]))} />
        </section>

        <section>
          <h3>Your footprints (STC-S)</h3>
          <p className="small muted">One per line: <code>STC-S</code>, <code>obs_id | STC-S</code> or <code>obs_id | kind | STC-S</code>. Any STC-S skycell reads: CIRCLE, BOX, POLYGON, UNION, INTERSECTION, DIFFERENCE, NOT, MOC.</p>
          <pre className="small">{'OBS-1 | uvis | UNION ICRS (POLYGON 53.10 -27.85 53.14 -27.85 53.14 -27.81 53.10 -27.81 POLYGON 53.15 -27.85 53.19 -27.85 53.19 -27.81 53.15 -27.81)\nOBS-2 | coronagraph | DIFFERENCE ICRS (BOX 150.0 2.2 0.05 0.05 CIRCLE 150.0 2.2 0.004)'}</pre>
          <input type="file" accept=".txt,.stcs,text/plain" disabled={!!busy} onChange={(e) => e.target.files[0] && act('footprints', () => api.uploadRegions(e.target.files[0]))} />
        </section>

        {busy && <div className="busy">Loading ({busy})… building the indexes can take a minute for millions of rows.</div>}
        <div className="log">{log.map((l, i) => <div key={i}>{l}</div>)}</div>
        <div className="actions"><button onClick={onClose} disabled={!!busy}>Close</button></div>
      </div>
    </div>
  )
}
