"""A small STC-S reader, and the geometry needed to draw regions and to "downgrade"
them to what pgSphere can store.

skycell stores any STC-S region (circles, polygons, boxes, UNION, INTERSECTION,
DIFFERENCE, NOT, MOC) in one ``skyregion`` value. pgSphere cannot, so an archive using
it keeps either

* one convex ``spoly`` round the whole footprint (the *hull*: what most ObsCore
  ``s_region`` columns on pgSphere hold), or
* one row per detector / mask (*pieces*), which only works for a UNION of shapes, or
  a DIFFERENCE of two such unions, and makes every query a boolean of sub-queries.

This module turns skycell's canonical STC-S text into both.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

SHAPES = {"CIRCLE", "POLYGON", "BOX", "POSITION"}
OPS = {"UNION", "INTERSECTION", "DIFFERENCE", "NOT"}
NUM = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$")


@dataclass
class Node:
    kind: str  # CIRCLE | POLYGON | BOX | UNION | INTERSECTION | DIFFERENCE | NOT | MOC
    coords: list[float] = field(default_factory=list)
    children: list["Node"] = field(default_factory=list)
    moc: str = ""


def _tokens(s: str) -> list[str]:
    return re.findall(r"\(|\)|[^\s()]+", s)


def parse(text: str) -> Node:
    toks = _tokens(text.strip())
    node, i = _parse(toks, 0)
    return node


def _parse(t: list[str], i: int) -> tuple[Node, int]:
    kw = t[i].upper()
    i += 1
    if kw == "MOC":
        parts = []
        while i < len(t) and t[i] not in "()" and t[i].upper() not in SHAPES | OPS | {"MOC"}:
            parts.append(t[i])
            i += 1
        return Node("MOC", moc=" ".join(parts)), i
    # skip frame / flavour tokens (ICRS, TOPOCENTER, ...)
    while i < len(t) and t[i] not in "()" and not NUM.match(t[i]) and t[i].upper() not in SHAPES | OPS:
        i += 1
    if kw in SHAPES:
        coords = []
        while i < len(t) and NUM.match(t[i]):
            coords.append(float(t[i]))
            i += 1
        return Node(kw, coords), i
    if kw in OPS:
        if t[i] != "(":
            raise ValueError(f"expected '(' after {kw}")
        i += 1
        children = []
        while t[i] != ")":
            child, i = _parse(t, i)
            children.append(child)
        return Node(kw, children=children), i + 1
    raise ValueError(f"unknown STC-S keyword {kw!r}")


# ---------------------------------------------------------------- spherical helpers


def _vec(ra: float, dec: float) -> tuple[float, float, float]:
    a, d = math.radians(ra), math.radians(dec)
    return (math.cos(d) * math.cos(a), math.cos(d) * math.sin(a), math.sin(d))


def _radec(v: tuple[float, float, float]) -> tuple[float, float]:
    x, y, z = v
    n = math.sqrt(x * x + y * y + z * z)
    return (math.degrees(math.atan2(y, x)) % 360.0, math.degrees(math.asin(max(-1.0, min(1.0, z / n)))))


def offset(ra0: float, dec0: float, xi: float, eta: float) -> tuple[float, float]:
    """Inverse gnomonic projection: tangent-plane offsets (deg) round (ra0, dec0) -> (ra, dec)."""
    a0, d0 = math.radians(ra0), math.radians(dec0)
    x, y = math.radians(xi), math.radians(eta)
    den = math.cos(d0) - y * math.sin(d0)
    ra = a0 + math.atan2(x, den)
    dec = math.atan2(math.sin(d0) + y * math.cos(d0), math.sqrt(x * x + den * den))
    return (math.degrees(ra) % 360.0, math.degrees(dec))


def project(ra0: float, dec0: float, ra: float, dec: float) -> tuple[float, float]:
    """Gnomonic projection of (ra, dec) round (ra0, dec0), in degrees."""
    a0, d0, a, d = map(math.radians, (ra0, dec0, ra, dec))
    cosc = math.sin(d0) * math.sin(d) + math.cos(d0) * math.cos(d) * math.cos(a - a0)
    xi = math.cos(d) * math.sin(a - a0) / cosc
    eta = (math.cos(d0) * math.sin(d) - math.sin(d0) * math.cos(d) * math.cos(a - a0)) / cosc
    return (math.degrees(xi), math.degrees(eta))


def circle_ring(ra: float, dec: float, r: float, n: int = 32) -> list[tuple[float, float]]:
    return [offset(ra, dec, r * math.sin(2 * math.pi * k / n), r * math.cos(2 * math.pi * k / n)) for k in range(n)]


def leaves(node: Node, role: str = "add") -> list[dict]:
    """Primitive shapes of a region, each with the role it plays (add / sub / clip)."""
    if node.kind == "CIRCLE":
        return [{"type": "circle", "role": role, "ra": node.coords[0], "dec": node.coords[1], "r": node.coords[2]}]
    if node.kind in ("POLYGON", "BOX"):
        c = node.coords
        if node.kind == "BOX":  # never in canonical text (skycell prints BOX as POLYGON)
            ra, dec, w, h = c
            pts = [offset(ra, dec, sx * w / 2, sy * h / 2) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        else:
            pts = list(zip(c[0::2], c[1::2]))
        return [{"type": "polygon", "role": role, "vertices": [list(p) for p in pts]}]
    if node.kind == "MOC":
        return [{"type": "moc", "role": role, "moc": node.moc}]
    if node.kind == "UNION":
        return [l for ch in node.children for l in leaves(ch, role)]
    if node.kind == "INTERSECTION":
        return [l for ch in node.children for l in leaves(ch, "clip" if role == "add" else role)]
    if node.kind == "DIFFERENCE":
        flip = "sub" if role == "add" else "add"
        return leaves(node.children[0], role) + [l for ch in node.children[1:] for l in leaves(ch, flip)]
    if node.kind == "NOT":
        flip = "sub" if role == "add" else "add"
        return [l for ch in node.children for l in leaves(ch, flip)]
    return []


def outline_points(node: Node) -> list[tuple[float, float]]:
    """Every point on the region's 'positive' boundary: used for its convex hull."""
    pts: list[tuple[float, float]] = []
    for lf in leaves(node):
        if lf["role"] == "sub":
            continue
        if lf["type"] == "circle":
            pts += circle_ring(lf["ra"], lf["dec"], lf["r"], 48)
        elif lf["type"] == "polygon":
            pts += [tuple(v) for v in lf["vertices"]]
    return pts


def convex_hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Convex hull on the sky, computed in the tangent plane at the points' mean direction."""
    if len(points) < 3:
        return points
    vs = [_vec(*p) for p in points]
    ra0, dec0 = _radec(tuple(sum(v[i] for v in vs) for i in range(3)))
    proj = sorted(set((round(x, 12), round(y, 12)) for x, y in (project(ra0, dec0, *p) for p in points)))

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in proj:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(proj):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    hull = lower[:-1] + upper[:-1]
    return [offset(ra0, dec0, x, y) for x, y in hull]


def spoly_text(pts: list[tuple[float, float]]) -> str:
    return "{" + ",".join(f"({ra:.10f}d,{dec:.10f}d)" for ra, dec in pts) + "}"


def scircle_text(ra: float, dec: float, r: float) -> str:
    return f"<({ra:.10f}d,{dec:.10f}d),{r:.10f}d>"


def legacy_pieces(node: Node) -> list[dict] | None:
    """Decompose into pgSphere rows (one per detector / mask), or None if pgSphere
    cannot hold the shape that way (INTERSECTION, NOT, MOC, nested differences)."""

    def flat_union(n: Node) -> list[Node] | None:
        if n.kind in ("CIRCLE", "POLYGON", "BOX"):
            return [n]
        if n.kind == "UNION":
            out = []
            for ch in n.children:
                sub = flat_union(ch)
                if sub is None:
                    return None
                out += sub
            return out
        return None

    def piece(n: Node, role: str) -> dict:
        lf = leaves(n, role)[0]
        if lf["type"] == "circle":
            return {"role": role, "circ": scircle_text(lf["ra"], lf["dec"], lf["r"]), "poly": None}
        return {"role": role, "circ": None, "poly": spoly_text([tuple(v) for v in lf["vertices"]])}

    adds = flat_union(node)
    if adds is not None:
        return [piece(n, "add") for n in adds]
    if node.kind == "DIFFERENCE" and len(node.children) == 2:
        a, b = flat_union(node.children[0]), flat_union(node.children[1])
        if a is not None and b is not None:
            return [piece(n, "add") for n in a] + [piece(n, "sub") for n in b]
    return None
