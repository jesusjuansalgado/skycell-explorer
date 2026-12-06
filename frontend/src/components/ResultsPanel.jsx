import { useState } from 'react'
import { ENGINE_STYLE } from '../api'

const ms = (v) => (v == null ? '—' : v < 1 ? `${v.toFixed(3)} ms` : v < 100 ? `${v.toFixed(2)} ms` : `${v.toFixed(0)} ms`)

/** The scan nodes that tell the story: custom scans, index scans, sequential scans. */
function keyNodes(nodes = []) {
  const scans = nodes.filter((n) => /Scan/.test(n))
  return [...new Set(scans)].slice(0, 3)
}

function Card({ engine, result, sql, note, agree, base, selected, onSelect, maxMs }) {
  const st = ENGINE_STYLE[engine] || { label: engine, color: '#ccc' }
  if (!sql) {
    return (
      <div className="card na" style={{ '--c': st.color }}>
        <div className="card-head"><span className="dot" />{st.label}</div>
        <div className="verdict no">✗ cannot express</div>
        <div className="small muted">{note || 'No way to ask this question.'}</div>
      </div>
    )
  }
  if (!result) return <div className="card pending" style={{ '--c': st.color }}><div className="card-head"><span className="dot" />{st.label}</div><div className="muted small">running…</div></div>
  if (result.error) {
    return (
      <div className="card err" style={{ '--c': st.color }}>
        <div className="card-head"><span className="dot" />{st.label}</div>
        <div className="verdict no">✗ error</div>
        <div className="small mono">{result.error.split('\n')[0]}</div>
      </div>
    )
  }
  const t = result.execution_ms + result.planning_ms
  const tb = base && !base.error ? base.execution_ms + base.planning_ms : null
  const ratio = tb && engine !== 'skycell' ? t / tb : null
  let verdict = null
  const single = result.row_count === 1 && result.columns.length === 1 ? result.rows[0][0] : null
  if (single != null) {
    verdict = <div className={`verdict ${engine === 'skycell' ? 'ref' : 'yes'}`}>{result.columns[0]} = <b>{Number(single).toLocaleString()}</b></div>
  } else if (engine !== 'skycell' && agree) {
    const parts = [agree.extra && `+${agree.extra} wrong`, agree.missing && `−${agree.missing} missed`,
      agree.differ && `${agree.differ} with a different ${agree.column || 'value'}`].filter(Boolean)
    verdict = parts.length
      ? <div className="verdict no">✗ {parts.join(', ')}</div>
      : <div className="verdict yes">✓ same rows as skycell</div>
  } else if (engine !== 'skycell' && base && !base.error) {
    verdict = result.row_count === base.row_count
      ? <div className="verdict yes">✓ {result.row_count} rows, as skycell</div>
      : <div className="verdict warn">≠ {result.row_count} rows vs {base.row_count}</div>
  } else if (engine === 'skycell') verdict = <div className="verdict ref">reference answer</div>
  const width = Math.max(2, Math.min(100, (Math.log10(1 + t * 100) / Math.log10(1 + maxMs * 100)) * 100))
  return (
    <button className={`card ${selected ? 'sel' : ''}`} style={{ '--c': st.color }} onClick={onSelect}
      title="Show this engine's rows on the sky">
      <div className="card-head"><span className="dot" />{st.label}<span className="rows">{result.row_count.toLocaleString()} rows</span></div>
      {verdict}
      <div className="timing">
        <div className="bar"><span style={{ width: `${width}%` }} /></div>
        <div className="tnum"><b>{ms(t)}</b>{ratio && <span className={ratio > 1.05 ? 'slower' : ratio < 0.95 ? 'faster' : ''}> ×{ratio < 0.1 ? ratio.toFixed(3) : ratio < 10 ? ratio.toFixed(1) : ratio.toFixed(0)}</span>}</div>
      </div>
      <div className="small muted">plan {ms(result.planning_ms)} · exec {ms(result.execution_ms)} · {result.buffers_hit + result.buffers_read} buffers</div>
      <div className="nodes">{keyNodes(result.plan_nodes).map((n) => <span key={n} className={`node ${/Skycell/.test(n) ? 'sc' : /Seq Scan/.test(n) ? 'seq' : ''}`}>{n}</span>)}</div>
      {note && <div className="small warnline">⚠ {note}</div>}
    </button>
  )
}

export default function ResultsPanel({ results, sqls, notes, agreement, displayEngine, setDisplayEngine, running, keyName }) {
  const [tab, setTab] = useState('rows')
  const engines = Object.keys(sqls)
  if (!engines.length) return <div className="results empty muted">Results, timings and plans appear here.</div>
  const base = results.skycell
  const times = Object.values(results).filter((r) => r && !r.error).map((r) => r.execution_ms + r.planning_ms)
  const maxMs = Math.max(1, ...times)
  const shown = results[displayEngine]
  return (
    <div className="results">
      <div className="cards">
        {engines.map((e) => (
          <Card key={e} engine={e} sql={sqls[e]} note={notes[e]} result={running && !results[e] ? null : results[e]}
            agree={agreement[e]} base={base} selected={displayEngine === e} onSelect={() => setDisplayEngine(e)} maxMs={maxMs} />
        ))}
      </div>
      {shown && !shown.error && (
        <div className="detail">
          <div className="tabs small-tabs">
            <span className="muted small">Showing <b style={{ color: ENGINE_STYLE[displayEngine]?.color }}>{ENGINE_STYLE[displayEngine]?.label}</b>:</span>
            {['rows', 'plan', 'sql'].map((t) => <button key={t} className={`tab ${tab === t ? 'on' : ''}`} onClick={() => setTab(t)}>{t === 'rows' ? `Rows (${shown.row_count.toLocaleString()})` : t === 'plan' ? 'Query plan' : 'SQL'}</button>)}
            {keyName && <span className="muted small">rows compared on <code>{keyName}</code></span>}
          </div>
          {tab === 'rows' && (
            <div className="table-wrap">
              <table>
                <thead><tr>{shown.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                <tbody>{shown.rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j}>{typeof v === 'number' ? (Number.isInteger(v) ? v : v.toFixed(6)) : String(v ?? '')}</td>)}</tr>)}</tbody>
              </table>
              {shown.row_count > shown.rows.length && <div className="muted small pad">first {shown.rows.length} of {shown.row_count.toLocaleString()} rows</div>}
            </div>
          )}
          {tab === 'plan' && <pre className="plan">{shown.plan_text.split('\n').map((l, i) => <div key={i} className={/Skycell/.test(l) ? 'hl' : /Seq Scan/.test(l) ? 'seq' : ''}>{l}</div>)}</pre>}
          {tab === 'sql' && <pre className="plan">{shown.sql}</pre>}
        </div>
      )}
    </div>
  )
}
