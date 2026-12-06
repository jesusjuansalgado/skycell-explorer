"""Geometry for the sky view.

* the constraint regions written in a query (any engine's spelling), so the browser can
  draw what was asked for: outlines of each primitive with its role, plus the exact shape
  filled as MOC cells computed by skycell (holes and gaps included);
* every stored footprint, as outlines, plus its pgSphere hull for comparison.
"""

from __future__ import annotations

import math
import re

from . import stcs
from .db import conn

NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_N = rf"\s*({NUM})\s*"
_LIST = rf"((?:\s*{NUM}\s*,)+\s*{NUM}\s*)"

PATTERNS = [
    # ADQL / skycell spellings, with or without the coordinate system
    ("stcs", re.compile(r"REGION\s*\(\s*'([^']+)'\s*\)", re.I)),
    ("circle", re.compile(rf"CIRCLE\s*\(\s*(?:'ICRS'\s*,)?{_N},{_N},\s*({NUM}(?:\s*/\s*{NUM})?)\s*\)", re.I)),
    ("polygon", re.compile(rf"POLYGON\s*\(\s*(?:'ICRS'\s*,)?{_LIST}\)", re.I)),
    ("box", re.compile(rf"\bBOX\s*\(\s*(?:'ICRS'\s*,)?{_N},{_N},{_N},{_N}\)", re.I)),
    # Q3C
    ("circle", re.compile(rf"q3c_radial_query\s*\(\s*[\w.]+\s*,\s*[\w.]+\s*,{_N},{_N},\s*({NUM})\s*\)", re.I)),
    ("polygon", re.compile(rf"q3c_poly_query\s*\(\s*[\w.]+\s*,\s*[\w.]+\s*,\s*ARRAY\s*\[{_LIST}\]", re.I)),
    # pgSphere
    ("circle", re.compile(rf"scircle\s*\(\s*spoint\s*\(\s*radians\s*\({_N}\)\s*,\s*radians\s*\({_N}\)\s*\)\s*,\s*radians\s*\(\s*({NUM})\s*\)\s*\)", re.I)),
    ("spoly", re.compile(r"spoly\s*'(\{[^']+\})'", re.I)),
    ("smoc", re.compile(r"smoc\s*\(\s*'([^']+)'\s*\)", re.I)),
]
POINT_RE = re.compile(rf"POINT\s*\(\s*(?:'ICRS'\s*,)?{_N},{_N}\)", re.I)
SPOINT_RE = re.compile(rf"spoint\s*\(\s*radians\s*\({_N}\)\s*,\s*radians\s*\({_N}\)\s*\)", re.I)


def _num(s: str) -> float:
    if "/" in s:
        a, b = s.split("/")
        return float(a) / float(b)
    return float(s)


def extract(sql: str) -> tuple[list[str], list[list[float]]]:
    """Constant regions (as STC-S) and constant points written in a query."""
    regions: list[tuple[int, str]] = []
    taken: list[tuple[int, int]] = []
    for kind, rx in PATTERNS:
        for m in rx.finditer(sql):
            if any(a <= m.start() < b for a, b in taken):
                continue  # inside a region already read (a CIRCLE inside a REGION string)
            taken.append((m.start(), m.end()))
            g = m.groups()
            if kind == "stcs":
                text = " ".join(g[0].split())
            elif kind == "smoc":
                text = "MOC " + g[0]
            elif kind == "circle":
                text = f"CIRCLE ICRS {_num(g[0])} {_num(g[1])} {_num(g[2])}"
            elif kind == "polygon":
                text = "POLYGON ICRS " + " ".join(str(_num(x)) for x in g[0].split(","))
            elif kind == "box":
                text = "BOX ICRS " + " ".join(g)
            else:  # spoly '{(1d,2d),(3d,4d)}'
                pts = re.findall(rf"\(\s*({NUM})d?\s*,\s*({NUM})d?\s*\)", g[0])
                text = "POLYGON ICRS " + " ".join(f"{a} {b}" for a, b in pts)
            regions.append((m.start(), text))
    regions.sort()
    pts = [[float(a), float(b)] for a, b in POINT_RE.findall(sql) + SPOINT_RE.findall(sql)]
    return list(dict.fromkeys(t for _, t in regions)), pts


# ---------------------------------------------------------------- MOC cells -> polygons


def parse_moc(text: str) -> list[tuple[int, int]]:
    cells, order = [], None
    for tok in text.replace(",", " ").split():
        if "/" in tok:
            o, rest = tok.split("/", 1)
            order = int(o)
            tok = rest
            if not tok:
                continue
        if order is None:
            continue
        if "-" in tok:
            a, b = tok.split("-")
            cells += [(order, p) for p in range(int(a), int(b) + 1)]
        else:
            cells.append((order, int(tok)))
    return cells


def cell_polygons(c, cells: list[tuple[int, int]], limit: int = 12_000) -> list[list[list[float]]]:
    """Corners of HEALPix cells; coarse cells (order < 3) are split so their edges bend right."""
    expanded: list[tuple[int, int]] = []
    for o, p in cells:
        if o < 3:
            k = 3 - o
            expanded += [(3, (p << (2 * k)) + j) for j in range(4**k)]
        else:
            expanded.append((o, p))
    expanded = expanded[:limit]
    if not expanded:
        return []
    rows = c.execute(
        "SELECT ext_skycell.skycell_cell_corners(o, p) FROM unnest(%s::int[], %s::int8[]) AS t(o, p)",
        ([o for o, _ in expanded], [p for _, p in expanded]),
    ).fetchall()
    return [[[r[0][i], r[0][i + 1]] for i in range(0, 8, 2)] for r in rows]


def _fill_order(area_deg2: float) -> int:
    """A MOC order whose cells are about 1/40 of the region's size."""
    size = math.sqrt(max(area_deg2, 1e-8))
    order = round(math.log2(58.6 / (size / 40)))
    return max(3, min(16, order))


def describe(c, text: str) -> dict:
    """Canonical text, primitive outlines and an exact MOC fill of one STC-S region."""
    canon, area = c.execute(
        "SELECT r::text, ext_skycell.area(r) FROM (SELECT %s::ext_skycell.skyregion AS r) s", (text,)
    ).fetchone()
    node = stcs.parse(canon)
    leaves = stcs.leaves(node)
    for lf in leaves:
        if lf["type"] == "moc":
            lf["cells"] = cell_polygons(c, parse_moc(lf.pop("moc")))
    order = _fill_order(area)
    moc = c.execute(
        "SELECT ext_skycell.skycell_moc(%s::ext_skycell.skyregion, %s)", (canon, order)
    ).fetchone()[0]
    cells = parse_moc(moc)
    if len(cells) > 12_000:  # too fine to ship: drop an order
        moc = c.execute("SELECT ext_skycell.skycell_moc(%s::ext_skycell.skyregion, %s)", (canon, order - 2)).fetchone()[0]
        cells = parse_moc(moc)
    return {
        "stcs": canon,
        "area_deg2": area,
        "leaves": leaves,
        "fill": cell_polygons(c, cells),
        "composite": node.kind not in ("CIRCLE", "POLYGON", "BOX"),
    }


def for_query(sql: str) -> dict:
    texts, points = extract(sql)
    out = {"regions": [], "points": points, "errors": []}
    with conn() as c:
        for t in texts[:12]:
            try:
                out["regions"].append(describe(c, t))
            except Exception as e:  # noqa: BLE001 -- a region skycell refuses: report, keep going
                out["errors"].append(f"{t[:60]}…: {str(e).splitlines()[0]}")
    return out


_region_cache: dict | None = None


def all_regions() -> list[dict]:
    """Every stored footprint: outlines by role, plus its pgSphere hull."""
    global _region_cache
    if _region_cache is not None:
        return _region_cache["data"]
    out = []
    with conn() as c:
        if not c.execute("SELECT to_regclass('sc.regions') IS NOT NULL").fetchone()[0]:
            return []
        hulls = dict(c.execute(
            "SELECT obs_id, s_region::text FROM legacy.regions"
        ).fetchall()) if c.execute("SELECT to_regclass('legacy.regions') IS NOT NULL").fetchone()[0] else {}
        c.execute("SET search_path TO sc, ext_skycell, ext_legacy, public")
        rows = c.execute("SELECT obs_id, kind, label, s_region::text FROM sc.regions ORDER BY obs_id").fetchall()
        for obs_id, kind, label, text in rows:
            node = stcs.parse(text)
            leaves = stcs.leaves(node)
            for lf in leaves:
                if lf["type"] == "moc":
                    lf["cells"] = cell_polygons(c, parse_moc(lf.pop("moc")))
            hull = []
            if obs_id in hulls:
                hull = [[math.degrees(float(a)), math.degrees(float(b))]
                        for a, b in re.findall(rf"\(\s*({NUM})\s*,\s*({NUM})\s*\)", hulls[obs_id])]
            out.append({"obs_id": obs_id, "kind": kind, "label": label, "stcs": text, "leaves": leaves, "hull": hull})
    _region_cache = {"data": out}
    return out


def invalidate() -> None:
    global _region_cache
    _region_cache = None
