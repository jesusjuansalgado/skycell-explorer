// Left sidebar: the showcase queries grouped by theme, with what each engine can do.

const BADGE = { skycell: 'skycell', pgsphere: 'pgS', pgsphere_pieces: 'pcs', q3c: 'Q3C' }

function Badges({ s }) {
  return (
    <span className="badges">
      {['skycell', 'pgsphere', 'q3c'].map((e) => {
        const can = !!s.sql[e]
        const caveat = can && s.notes?.[e]
        const cls = !can ? 'no' : caveat ? 'warn' : 'yes'
        return <span key={e} className={`badge ${cls}`} title={s.notes?.[e] || (can ? 'supported' : 'not expressible')}>{BADGE[e]}</span>
      })}
    </span>
  )
}

export default function ShowcaseList({ showcases, selected, onSelect, onFree }) {
  const groups = []
  for (const s of showcases) {
    let g = groups.find((x) => x.name === s.category)
    if (!g) groups.push((g = { name: s.category, items: [] }))
    g.items.push(s)
  }
  return (
    <aside className="sidebar">
      <div className="side-head">Showcase queries</div>
      {groups.map((g) => (
        <div key={g.name} className="group">
          <div className="group-name">{g.name}</div>
          {g.items.map((s) => (
            <button key={s.id} className={`item ${selected === s.id ? 'sel' : ''}`} onClick={() => onSelect(s)}>
              <div className="item-title">{s.title}</div>
              <Badges s={s} />
            </button>
          ))}
        </div>
      ))}
      <div className="group">
        <div className="group-name">Your own</div>
        <button className={`item ${selected === 'free' ? 'sel' : ''}`} onClick={onFree}>
          <div className="item-title">Free ADQL query</div>
          <span className="muted small">translated for both stacks</span>
        </button>
      </div>
      <div className="side-foot">
        <span className="badge yes">✓</span> indexed&nbsp;
        <span className="badge warn">!</span> with caveats&nbsp;
        <span className="badge no">✗</span> not expressible
      </div>
    </aside>
  )
}
