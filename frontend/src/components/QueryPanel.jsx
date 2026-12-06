import { useEffect, useState } from 'react'
import CodeMirror from '@uiw/react-codemirror'
import { sql as sqlLang, PostgreSQL } from '@codemirror/lang-sql'
import { EditorView } from '@codemirror/view'
import { ENGINE_STYLE } from '../api'

const ext = [sqlLang({ dialect: PostgreSQL, upperCaseKeywords: true }), EditorView.lineWrapping]

function Editor({ value, onChange, readOnly, minHeight = '120px' }) {
  return (
    <CodeMirror value={value || ''} onChange={onChange} extensions={ext} theme="dark" readOnly={readOnly}
      basicSetup={{ lineNumbers: false, foldGutter: false, highlightActiveLine: false }}
      minHeight={minHeight} className="cm" />
  )
}

export default function QueryPanel({ showcase, selected, sqls, setSqls, notes, adql, setAdql, onRun, onRunFree, running, error }) {
  const engines = Object.keys(sqls)
  const [tab, setTab] = useState('skycell')
  useEffect(() => { setTab('skycell') }, [selected])

  if (!selected) {
    return (
      <aside className="panel query intro">
        <h2>Pick a showcase query</h2>
        <p>Each one asks a single sky question on three PostgreSQL indexes over the <b>same</b> data:
          <b style={{ color: ENGINE_STYLE.skycell.color }}> skycell</b>,
          <b style={{ color: ENGINE_STYLE.pgsphere.color }}> pgSphere</b> and
          <b style={{ color: ENGINE_STYLE.q3c.color }}> Q3C</b>. Every query runs live: the timings, plans and row-by-row agreement come from the database.</p>
        <p>The sky shows the whole catalogue, the region the query asks for (drawn as skycell sees it, holes and gaps included) and what each engine returned. Rows another engine gets wrong are marked in red (extra) or amber (missing).</p>
        <p className="muted">Or write your own ADQL: it is translated for skycell and for the pgSphere + Q3C pair an archive uses today.</p>
      </aside>
    )
  }

  return (
    <aside className="panel query">
      {selected === 'free' ? (
        <>
          <h2>Free ADQL</h2>
          <p className="muted small">Tables: <code>sources(id, ra, dec, mag)</code>, <code>targets(id, ra, dec)</code>, <code>regions(obs_id, kind, label, s_region)</code>. Geometry is translated with skycell's reference translator; <code>TOP n</code> becomes <code>LIMIT n</code>.</p>
          <Editor value={adql} onChange={setAdql} minHeight="170px" />
          <div className="actions">
            <button className="primary" disabled={running} onClick={onRunFree}>{running ? 'Running…' : 'Translate & run on both'}</button>
          </div>
        </>
      ) : (
        <>
          <div className="eyebrow">{showcase?.category}</div>
          <h2>{showcase?.title}</h2>
          <p>{showcase?.summary}</p>
          <div className="why"><b>Why it matters.</b> {showcase?.why}</div>
        </>
      )}

      {engines.length > 0 && (
        <>
          <div className="tabs">
            {engines.map((e) => (
              <button key={e} className={`tab ${tab === e ? 'on' : ''} ${sqls[e] ? '' : 'na'}`} onClick={() => setTab(e)}
                style={{ '--c': ENGINE_STYLE[e]?.color }}>
                {ENGINE_STYLE[e]?.label || e}{!sqls[e] && ' ✗'}
              </button>
            ))}
          </div>
          {sqls[tab] ? (
            <Editor value={sqls[tab]} onChange={(v) => setSqls((s) => ({ ...s, [tab]: v }))} minHeight="150px" />
          ) : (
            <div className="na-box">
              <b>Not expressible.</b> {notes[tab] || 'This engine has no way to ask this question.'}
            </div>
          )}
          {sqls[tab] && notes[tab] && <div className="note">⚠ {notes[tab]}</div>}
          <div className="actions">
            <button className="primary" disabled={running} onClick={onRun}>{running ? 'Running…' : 'Run on every engine'}</button>
            <span className="muted small">edit any engine's SQL, then run again</span>
          </div>
        </>
      )}
      {error && <div className="error">{error}</div>}
    </aside>
  )
}
