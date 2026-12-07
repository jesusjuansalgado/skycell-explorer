import { useEffect, useRef, useState, useCallback } from 'react'
import { geoOrthographic, geoPath, geoCircle, geoArea } from 'd3-geo'
import { geoMollweide } from 'd3-geo-projection'
import { DIFF, REGION, ENGINE_STYLE } from '../api'

const SC = ENGINE_STYLE.skycell.color
const alpha = (hex, a) => `rgba(${parseInt(hex.slice(1, 3), 16)},${parseInt(hex.slice(3, 5), 16)},${parseInt(hex.slice(5, 7), 16)},${a})`

const RAD = Math.PI / 180

// ------------------------------------------------------------------ geometry helpers

/** Unit vectors for a flat [ra, dec, (mag), ra, dec, ...] array, for fast hemisphere culling. */
function toVectors(flat, stride) {
  const n = flat.length / stride
  const xyz = new Float32Array(n * 3)
  for (let i = 0; i < n; i++) {
    const a = flat[i * stride] * RAD, d = flat[i * stride + 1] * RAD
    xyz[i * 3] = Math.cos(d) * Math.cos(a)
    xyz[i * 3 + 1] = Math.cos(d) * Math.sin(a)
    xyz[i * 3 + 2] = Math.sin(d)
  }
  return xyz
}

const vec = (ra, dec) => [Math.cos(dec * RAD) * Math.cos(ra * RAD), Math.cos(dec * RAD) * Math.sin(ra * RAD), Math.sin(dec * RAD)]

/** A closed ring as a polygon whose interior is the small side (d3 wants clockwise exteriors). */
function polygon(ring) {
  const closed = [...ring, ring[0]]
  const p = { type: 'Polygon', coordinates: [closed] }
  return geoArea(p) > 2 * Math.PI ? { type: 'Polygon', coordinates: [closed.slice().reverse()] } : p
}
const line = (ring) => ({ type: 'LineString', coordinates: [...ring, ring[0]] })
// precision is the angular step round the circumference (degrees): 72 vertices per circle
const circle = (ra, dec, r) => geoCircle().center([ra, dec]).radius(r).precision(5)()

/** Outline geometry of one primitive leaf (circle / polygon / MOC cells). */
function leafShapes(leaf) {
  if (leaf.type === 'circle') return [circle(leaf.ra, leaf.dec, leaf.r)]
  if (leaf.type === 'polygon') return [line(leaf.vertices)]
  if (leaf.type === 'moc') return (leaf.cells || []).map(line)
  return []
}
function leafFill(leaf) {
  if (leaf.type === 'circle') return [circle(leaf.ra, leaf.dec, leaf.r)]
  if (leaf.type === 'polygon') return [polygon(leaf.vertices)]
  if (leaf.type === 'moc') return (leaf.cells || []).map(polygon)
  return []
}
function leafCentre(leaf) {
  if (leaf.type === 'circle') return [leaf.ra, leaf.dec]
  if (leaf.type === 'polygon') return leaf.vertices[0]
  if (leaf.type === 'moc' && leaf.cells?.length) return leaf.cells[0][0]
  return null
}

/** RA/Dec graticule lines round the view, sampled densely so parallels bend. */
function graticule(ra0, dec0, fov) {
  const steps = [30, 15, 10, 5, 2, 1, 0.5, 0.25, 0.1, 0.05, 0.02, 0.01]
  const step = steps.find((s) => fov / s >= 2.5) ?? 0.01
  const span = Math.min(180, fov * 1.6)
  const lines = []
  const dLo = Math.max(-90, Math.floor((dec0 - span) / step) * step)
  const dHi = Math.min(90, Math.ceil((dec0 + span) / step) * step)
  const wide = fov > 50 || Math.abs(dec0) + span > 80
  const raSpan = wide ? 180 : Math.min(180, span / Math.max(0.05, Math.cos(Math.min(89, Math.abs(dec0) + span) * RAD)))
  const rLo = Math.floor((ra0 - raSpan) / step) * step
  const rHi = Math.ceil((ra0 + raSpan) / step) * step
  const n = 48
  for (let r = rLo; r <= rHi + 1e-9; r += step) {
    const pts = []
    for (let k = 0; k <= n; k++) pts.push([r, dLo + ((dHi - dLo) * k) / n])
    lines.push(pts)
  }
  for (let d = dLo; d <= dHi + 1e-9; d += step) {
    if (Math.abs(d) >= 90) continue
    const pts = []
    for (let k = 0; k <= n * 2; k++) pts.push([rLo + ((rHi - rLo) * k) / (n * 2), d])
    lines.push(pts)
  }
  return { geo: { type: 'MultiLineString', coordinates: lines }, step }
}

function fmtRa(ra) {
  const h = ((ra % 360) + 360) % 360 / 15
  const hh = Math.floor(h), mm = Math.floor((h - hh) * 60), ss = ((h - hh) * 60 - mm) * 60
  return `${String(hh).padStart(2, '0')}h${String(mm).padStart(2, '0')}m${ss.toFixed(1).padStart(4, '0')}s`
}
function fmtDec(dec) {
  const s = dec < 0 ? '−' : '+', a = Math.abs(dec)
  const dd = Math.floor(a), mm = Math.floor((a - dd) * 60), ss = ((a - dd) * 60 - mm) * 60
  return `${s}${String(dd).padStart(2, '0')}°${String(mm).padStart(2, '0')}′${ss.toFixed(0).padStart(2, '0')}″`
}
export function fmtAngle(deg) {
  if (deg >= 1) return `${deg.toFixed(deg >= 10 ? 0 : 1)}°`
  if (deg * 60 >= 1) return `${(deg * 60).toFixed(1)}′`
  return `${(deg * 3600).toFixed(1)}″`
}

// ------------------------------------------------------------------ component

export default function SkyView({
  sources, targets, regions, coneSources, overlay, result, diff, regionMarks,
  focus, layers, mode, onView,
}) {
  const wrapRef = useRef(null)
  const canvasRef = useRef(null)
  const view = useRef({ ra: 266.4, dec: -29.0, fov: 120 })
  const size = useRef({ w: 800, h: 600 })
  const raf = useRef(0)
  const offscreen = useRef(null)
  const [hover, setHover] = useState(null)
  const [, setTick] = useState(0)

  // Precomputed unit vectors for culling.
  const srcVec = useRef(null)
  const coneVec = useRef(null)
  useEffect(() => { srcVec.current = sources ? toVectors(sources.data, 3) : null; redraw() }, [sources]) // eslint-disable-line
  useEffect(() => { coneVec.current = coneSources ? toVectors(coneSources.data, 3) : null; redraw() }, [coneSources]) // eslint-disable-line

  // Region outlines are built once per region list.
  const regionGeo = useRef([])
  useEffect(() => {
    regionGeo.current = (regions || []).map((r) => {
      const c = r.leaves.map(leafCentre).find(Boolean) || [0, 0]
      return {
        obs_id: r.obs_id,
        centre: vec(c[0], c[1]),
        centreRaDec: c,
        outlines: r.leaves.map((lf) => ({ role: lf.role, shapes: leafShapes(lf) })),
        fills: r.leaves.filter((lf) => lf.role !== 'sub').flatMap(leafFill),
        holes: r.leaves.filter((lf) => lf.role === 'sub').flatMap(leafFill),
        hull: r.hull?.length > 2 ? line(r.hull) : null,
      }
    })
    redraw()
  }, [regions]) // eslint-disable-line

  const overlayGeo = useRef(null)
  useEffect(() => {
    overlayGeo.current = overlay && {
      fills: overlay.regions.flatMap((r) => r.fill.map(polygon)),
      outlines: overlay.regions.flatMap((r) => r.leaves.map((lf) => ({ role: lf.role, shapes: leafShapes(lf) }))),
      points: overlay.points,
    }
    redraw()
  }, [overlay]) // eslint-disable-line

  useEffect(() => { redraw() }, [result, diff, regionMarks, layers, mode]) // eslint-disable-line

  const projection = useCallback(() => {
    const { w, h } = size.current
    const { ra, dec, fov } = view.current
    if (mode === 'allsky') {
      const p = geoMollweide().reflectX(true).rotate([-ra, 0]).precision(0.1)
      p.fitExtent([[12, 12], [w - 12, h - 12]], { type: 'Sphere' })
      p.scale(p.scale() * Math.max(1, 180 / fov)).translate([w / 2, h / 2])
      // keep the chosen declination at the centre when zoomed in
      const [, y] = p([ra, dec])
      p.translate([w / 2, h / 2 - (y - h / 2)])
      return p
    }
    const s = (Math.min(w, h) / 2) / Math.sin(Math.min(fov, 90) * RAD)
    return geoOrthographic().reflectX(true).rotate([-ra, -dec]).translate([w / 2, h / 2]).scale(s).precision(0.05)
  }, [mode])

  // ---------------------------------------------------------------- draw
  const draw = useCallback(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const { w, h } = size.current
    const dpr = window.devicePixelRatio || 1
    const ctx = canvas.getContext('2d')
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, w, h)
    const proj = projection()
    const path = geoPath(proj, ctx)
    const { ra, dec, fov } = view.current
    const c = vec(ra, dec)
    // Points behind the globe are culled by the dot product; in all-sky mode nothing is hidden.
    const minDot = mode === 'allsky' ? -2 : Math.cos(Math.min(90, fov * 1.8) * RAD)
    const visible = (x, y, z) => x * c[0] + y * c[1] + z * c[2] > minDot

    // sky
    ctx.beginPath(); path({ type: 'Sphere' })
    const grad = ctx.createRadialGradient(w / 2, h / 2, 0, w / 2, h / 2, Math.max(w, h) * 0.7)
    grad.addColorStop(0, '#0c1428'); grad.addColorStop(1, '#060a16')
    ctx.fillStyle = grad; ctx.fill()
    ctx.strokeStyle = 'rgba(120,140,200,0.35)'; ctx.lineWidth = 1; ctx.stroke()

    // graticule
    const g = graticule(ra, dec, fov)
    ctx.beginPath(); path(g.geo)
    ctx.strokeStyle = 'rgba(120,150,220,0.13)'; ctx.lineWidth = 1; ctx.stroke()

    const ptSize = fov < 0.3 ? 2.6 : fov < 2 ? 2 : fov < 15 ? 1.4 : 1.1

    // catalogue: the sample everywhere, plus the dense cone the viewer fetched for small fields
    const drawCatalogue = (flat, vecs, alphaScale) => {
      if (!flat || !vecs) return
      const n = flat.length / 3
      for (let i = 0; i < n; i++) {
        if (!visible(vecs[i * 3], vecs[i * 3 + 1], vecs[i * 3 + 2])) continue
        const p = proj([flat[i * 3], flat[i * 3 + 1]])
        if (!p || p[0] < -2 || p[1] < -2 || p[0] > w + 2 || p[1] > h + 2) continue
        const mag = flat[i * 3 + 2] || 18
        const b = Math.max(0.15, Math.min(1, (22 - mag) / 8)) * alphaScale
        ctx.fillStyle = `rgba(190,205,255,${b})`
        ctx.fillRect(p[0] - ptSize / 2, p[1] - ptSize / 2, ptSize, ptSize)
      }
    }
    if (layers.catalogue) {
      drawCatalogue(sources?.data, srcVec.current, 0.55)
      if (coneSources && fov < 6) drawCatalogue(coneSources.data, coneVec.current, 0.75)
    }

    // second catalogue (cross-match targets)
    if (layers.targets && targets?.data) {
      ctx.strokeStyle = 'rgba(255,134,200,0.75)'; ctx.lineWidth = 1
      const t = targets.data, s = fov < 2 ? 5 : 3
      ctx.beginPath()
      for (let i = 0; i < t.length; i += 2) {
        const v = vec(t[i], t[i + 1])
        if (!visible(...v)) continue
        const p = proj([t[i], t[i + 1]])
        if (!p || p[0] < 0 || p[1] < 0 || p[0] > w || p[1] > h) continue
        ctx.moveTo(p[0] - s, p[1]); ctx.lineTo(p[0] + s, p[1]); ctx.moveTo(p[0], p[1] - s); ctx.lineTo(p[0], p[1] + s)
      }
      ctx.stroke()
    }

    // stored footprints
    const marks = regionMarks || {}
    if (Object.keys(marks).length) {
      // Fills of the footprints a query returned, holes (masks) punched out, on their own layer.
      const off = offscreen.current || (offscreen.current = document.createElement('canvas'))
      off.width = canvas.width; off.height = canvas.height
      const octx = off.getContext('2d')
      octx.setTransform(dpr, 0, 0, dpr, 0, 0)
      const opath = geoPath(proj, octx)
      for (const r of regionGeo.current) {
        const mark = marks[r.obs_id]
        if (!mark || !visible(...r.centre)) continue
        octx.globalCompositeOperation = 'source-over'
        octx.beginPath(); r.fills.forEach((f) => opath(f))
        octx.fillStyle = mark === 'match' ? alpha(SC, 0.30) : mark === 'extra' ? 'rgba(255,84,104,0.32)' : 'rgba(255,209,102,0.30)'
        octx.fill()
        if (r.holes.length) {
          octx.globalCompositeOperation = 'destination-out'
          octx.beginPath(); r.holes.forEach((f) => opath(f)); octx.fillStyle = '#000'; octx.fill()
        }
      }
      ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.drawImage(off, 0, 0); ctx.restore()
    }
    if (layers.footprints || Object.keys(marks).length) {
      for (const r of regionGeo.current) {
        if (!visible(...r.centre)) continue
        const mark = marks[r.obs_id]
        if (!layers.footprints && !mark) continue
        for (const o of r.outlines) {
          ctx.beginPath(); o.shapes.forEach((s) => path(s))
          ctx.setLineDash(o.role === 'sub' ? [4, 3] : o.role === 'clip' ? [1, 3] : [])
          ctx.strokeStyle = mark
            ? (mark === 'match' ? SC : mark === 'extra' ? DIFF.extra : DIFF.missing)
            : o.role === 'sub' ? 'rgba(255,120,140,0.55)' : 'rgba(170,185,230,0.55)'
          ctx.lineWidth = mark ? 1.6 : 0.9
          ctx.stroke()
        }
        ctx.setLineDash([])
        if (layers.hulls && r.hull) {
          ctx.beginPath(); path(r.hull); ctx.setLineDash([2, 3])
          ctx.strokeStyle = 'rgba(122,162,255,0.7)'; ctx.lineWidth = 1; ctx.stroke(); ctx.setLineDash([])
        }
        if (mark && fov < 4) {
          const p = proj(r.centreRaDec)
          if (p) { ctx.fillStyle = '#e8eeff'; ctx.font = '11px ui-monospace, monospace'; ctx.fillText(r.obs_id, p[0] + 6, p[1] - 6) }
        }
      }
    }

    // the query's constraint: exact shape as skycell MOC cells, plus primitive outlines by role
    const ov = overlayGeo.current
    if (layers.constraint && ov) {
      ctx.beginPath(); ov.fills.forEach((f) => path(f))
      ctx.fillStyle = REGION.fill; ctx.fill()
      for (const o of ov.outlines) {
        ctx.beginPath(); o.shapes.forEach((s) => path(s))
        ctx.setLineDash(o.role === 'sub' ? [5, 4] : o.role === 'clip' ? [1, 3] : [])
        ctx.strokeStyle = o.role === 'sub' ? '#ff6b81' : o.role === 'clip' ? '#ffd166' : REGION.line
        ctx.lineWidth = 1.6; ctx.stroke()
      }
      ctx.setLineDash([])
      for (const [pra, pdec] of ov.points || []) {
        const p = proj([pra, pdec]); if (!p || !visible(...vec(pra, pdec))) continue
        ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 1.5
        ctx.beginPath(); ctx.arc(p[0], p[1], 7, 0, 2 * Math.PI)
        ctx.moveTo(p[0] - 12, p[1]); ctx.lineTo(p[0] - 4, p[1]); ctx.moveTo(p[0] + 4, p[1]); ctx.lineTo(p[0] + 12, p[1])
        ctx.moveTo(p[0], p[1] - 12); ctx.lineTo(p[0], p[1] - 4); ctx.moveTo(p[0], p[1] + 4); ctx.lineTo(p[0], p[1] + 12)
        ctx.stroke()
      }
    }

    // query results, then what another engine returned differently
    const plot = (pts, color, r, hollow = false) => {
      if (!pts) return
      ctx.fillStyle = color; ctx.strokeStyle = color; ctx.lineWidth = 1.4
      for (const [pra, pdec] of pts) {
        if (!visible(...vec(pra, pdec))) continue
        const p = proj([pra, pdec])
        if (!p || p[0] < -5 || p[1] < -5 || p[0] > w + 5 || p[1] > h + 5) continue
        if (hollow) { ctx.beginPath(); ctx.arc(p[0], p[1], r + 1.5, 0, 2 * Math.PI); ctx.stroke() }
        else ctx.fillRect(p[0] - r, p[1] - r, r * 2, r * 2)
      }
    }
    if (layers.results && result?.points) plot(result.points, result.color, fov < 1 ? 1.8 : 1.2)
    if (layers.results && diff) {
      plot(diff.extra, DIFF.extra, fov < 1 ? 2.6 : 2)
      plot(diff.missing, DIFF.missing, fov < 1 ? 2.6 : 2, true)
    }
  }, [projection, sources, coneSources, targets, layers, result, diff, regionMarks, mode])

  const redraw = useCallback(() => {
    cancelAnimationFrame(raf.current)
    raf.current = requestAnimationFrame(() => draw())
  }, [draw])

  // ---------------------------------------------------------------- size, focus, interaction
  useEffect(() => {
    const ro = new ResizeObserver(([e]) => {
      const { width, height } = e.contentRect
      size.current = { w: width, h: height }
      const dpr = window.devicePixelRatio || 1
      const cv = canvasRef.current
      cv.width = width * dpr; cv.height = height * dpr
      cv.style.width = `${width}px`; cv.style.height = `${height}px`
      redraw()
    })
    ro.observe(wrapRef.current)
    return () => ro.disconnect()
  }, [redraw])

  const notify = useCallback(() => {
    const { w, h } = size.current
    onView?.({ ...view.current, aspect: Math.hypot(w, h) / Math.max(1, Math.min(w, h)) })
    setTick((t) => t + 1)
  }, [onView])

  // Fly to a showcase's field.
  useEffect(() => {
    if (!focus) return
    const from = { ...view.current }
    const to = { ra: focus[0], dec: focus[1], fov: focus[2] }
    let dra = to.ra - from.ra
    if (dra > 180) dra -= 360
    if (dra < -180) dra += 360
    const t0 = performance.now(), T = 900
    let id
    const step = (t) => {
      const k = Math.min(1, (t - t0) / T)
      const e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2
      // zoom out a little mid-flight when travelling far
      const lf = Math.log(from.fov) + (Math.log(to.fov) - Math.log(from.fov)) * e
      view.current = { ra: (from.ra + dra * e + 360) % 360, dec: from.dec + (to.dec - from.dec) * e, fov: Math.exp(lf) }
      draw()
      if (k < 1) id = requestAnimationFrame(step)
      else notify()
    }
    id = requestAnimationFrame(step)
    return () => cancelAnimationFrame(id)
  }, [focus]) // eslint-disable-line

  const drag = useRef(null)
  const onPointerDown = (e) => {
    drag.current = { x: e.clientX, y: e.clientY, ...view.current }
    e.currentTarget.setPointerCapture(e.pointerId)
  }
  const onPointerMove = (e) => {
    const rect = canvasRef.current.getBoundingClientRect()
    const p = projection().invert?.([e.clientX - rect.left, e.clientY - rect.top])
    setHover(p && Number.isFinite(p[0]) ? p : null)
    if (!drag.current) return
    const s = projection().scale()
    const dx = e.clientX - drag.current.x, dy = e.clientY - drag.current.y
    const ddec = (dy / s) / RAD
    const dec = Math.max(-89.9, Math.min(89.9, drag.current.dec + ddec))
    const dra = (dx / s) / RAD / Math.max(0.1, Math.cos(dec * RAD))
    view.current = { ...view.current, ra: ((drag.current.ra + dra) % 360 + 360) % 360, dec }
    redraw()
  }
  const onPointerUp = () => { if (drag.current) { drag.current = null; notify() } }
  useEffect(() => {
    const cv = canvasRef.current
    let timer
    const onWheel = (e) => {
      e.preventDefault()
      const fov = Math.max(0.005, Math.min(180, view.current.fov * Math.exp(e.deltaY * 0.0015)))
      view.current = { ...view.current, fov }
      redraw()
      clearTimeout(timer); timer = setTimeout(notify, 200)
    }
    cv.addEventListener('wheel', onWheel, { passive: false })
    return () => cv.removeEventListener('wheel', onWheel)
  }, [redraw, notify])

  const v = view.current
  return (
    <div className="sky" ref={wrapRef}>
      <canvas ref={canvasRef} onPointerDown={onPointerDown} onPointerMove={onPointerMove}
        onPointerUp={onPointerUp} onPointerLeave={() => setHover(null)} />
      <div className="sky-hud bottom-left">
        {hover ? <>{fmtRa(hover[0])} {fmtDec(hover[1])} <span className="muted">({hover[0].toFixed(4)}, {hover[1].toFixed(4)})</span></> : <span className="muted">drag to pan · scroll to zoom</span>}
      </div>
      <div className="sky-hud bottom-right">
        centre {v.ra.toFixed(3)}, {v.dec.toFixed(3)} · field {fmtAngle(v.fov)}
      </div>
    </div>
  )
}
