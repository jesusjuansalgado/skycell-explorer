"""Synthetic observation footprints, written in STC-S.

The shapes mimic real instruments (see skycell's README, "Composite regions"): beams,
tiles, rotated detectors, non-convex fields, CCDs with gaps, eight-detector cameras,
coronagraph masks, annuli, mosaics, survey tiles less bright-star masks, vignetted
fields and MOC footprints. A handful of "hero" footprints sit at fixed places so
that the showcase queries always have something telling to show.
"""

from __future__ import annotations

import math
import random

from .stcs import offset


def _poly(ra0: float, dec0: float, pts: list[tuple[float, float]], pa: float) -> str:
    """POLYGON from tangent-plane offsets (deg) round (ra0, dec0), rotated by pa (deg)."""
    c, s = math.cos(math.radians(pa)), math.sin(math.radians(pa))
    out = []
    for x, y in pts:
        ra, dec = offset(ra0, dec0, x * c - y * s, x * s + y * c)
        out.append(f"{ra:.6f} {dec:.6f}")
    return "POLYGON " + " ".join(out)


def _rect(cx: float, cy: float, w: float, h: float) -> list[tuple[float, float]]:
    return [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2), (cx + w / 2, cy + h / 2), (cx - w / 2, cy + h / 2)]


def _circle(ra0, dec0, x, y, r) -> str:
    ra, dec = offset(ra0, dec0, x, y)
    return f"CIRCLE {ra:.6f} {dec:.6f} {r:.6f}"


# ---------------------------------------------------------------- one footprint per kind


def beam(ra, dec, rng):
    return f"CIRCLE ICRS {ra:.6f} {dec:.6f} {rng.uniform(0.05, 0.35):.6f}"


def tile(ra, dec, rng):
    w = rng.uniform(0.1, 0.5)
    return f"BOX ICRS {ra:.6f} {dec:.6f} {w:.6f} {w * rng.uniform(0.6, 1.0):.6f}"


def acs(ra, dec, rng):
    """A rotated, slightly skewed quadrilateral (an HST ACS/WFC-like field)."""
    s = rng.uniform(0.05, 0.12)
    pts = [(-s, -s * 0.9), (s * 1.05, -s), (s, s), (-s * 0.95, s * 1.02)]
    return "POLYGON ICRS " + _poly(ra, dec, pts, rng.uniform(0, 360))[8:]


def chevron(ra, dec, rng):
    """A non-convex field: an L or a U (e.g. a slit-mask layout or a chip with a dead quadrant)."""
    s = rng.uniform(0.06, 0.2)
    if rng.random() < 0.5:  # L
        pts = [(-s, -s), (s, -s), (s, -s / 3), (-s / 3, -s / 3), (-s / 3, s), (-s, s)]
    else:  # U
        pts = [(-s, -s), (s, -s), (s, s), (s / 2, s), (s / 2, -s / 2), (-s / 2, -s / 2), (-s / 2, s), (-s, s)]
    return "POLYGON ICRS " + _poly(ra, dec, pts, rng.uniform(0, 360))[8:]


def uvis(ra, dec, rng, pa=None):
    """Two CCDs either side of a gap (WFC3/UVIS-like)."""
    w, h, gap = 0.045, 0.022, 0.0035
    pa = rng.uniform(0, 360) if pa is None else pa
    a = _poly(ra, dec, _rect(0, -(h + gap) / 2, w, h), pa)
    b = _poly(ra, dec, _rect(0, (h + gap) / 2, w, h), pa)
    return f"UNION ICRS ({a} {b})"


def nircam(ra, dec, rng, pa=None):
    """Eight detectors in two modules of 2x2, with gaps (JWST NIRCam SW-like)."""
    d, g, mg = 0.0178, 0.0014, 0.0122
    pa = rng.uniform(0, 360) if pa is None else pa
    polys = []
    for module in (-1, 1):
        mx = module * (mg / 2 + d + g / 2)
        for ix in (-1, 1):
            for iy in (-1, 1):
                polys.append(_poly(ra, dec, _rect(mx + ix * (d + g) / 2, iy * (d + g) / 2, d, d), pa))
    return "UNION ICRS (" + " ".join(polys) + ")"


def coronagraph(ra, dec, rng):
    s = rng.uniform(0.02, 0.06)
    return f"DIFFERENCE ICRS ({_poly(ra, dec, _rect(0, 0, s, s), rng.uniform(0, 90))} CIRCLE {ra:.6f} {dec:.6f} {s * 0.12:.6f})"


def annulus(ra, dec, rng):
    r = rng.uniform(0.1, 0.4)
    return f"DIFFERENCE ICRS (CIRCLE {ra:.6f} {dec:.6f} {r:.6f} CIRCLE {ra:.6f} {dec:.6f} {r * rng.uniform(0.4, 0.7):.6f})"


def mosaic(ra, dec, rng):
    """Overlapping radio beams along a line (a mosaic)."""
    r = rng.uniform(0.08, 0.2)
    n = rng.randint(3, 5)
    pa = math.radians(rng.uniform(0, 180))
    step = r * 1.4
    circles = [
        _circle(ra, dec, (k - (n - 1) / 2) * step * math.cos(pa), (k - (n - 1) / 2) * step * math.sin(pa), r)
        for k in range(n)
    ]
    return "UNION ICRS (" + " ".join(circles) + ")"


def masked_tile(ra, dec, rng):
    """A survey exposure less the circles masking its bright stars."""
    s = rng.uniform(0.2, 0.5)
    masks = [
        _circle(ra, dec, rng.uniform(-s / 2.5, s / 2.5), rng.uniform(-s / 2.5, s / 2.5), rng.uniform(0.02, 0.06))
        for _ in range(rng.randint(2, 5))
    ]
    return f"DIFFERENCE ICRS ({_poly(ra, dec, _rect(0, 0, s, s), 0)} UNION ({' '.join(masks)}))"


def vignetted(ra, dec, rng):
    """A square detector seen through a round aperture: an INTERSECTION."""
    s = rng.uniform(0.1, 0.3)
    return f"INTERSECTION ICRS ({_poly(ra, dec, _rect(0, 0, s, s), rng.uniform(0, 90))} CIRCLE {ra:.6f} {dec:.6f} {s * 0.62:.6f})"


KINDS = {
    "beam": beam,
    "tile": tile,
    "acs": acs,
    "chevron": chevron,
    "uvis": uvis,
    "nircam": nircam,
    "coronagraph": coronagraph,
    "annulus": annulus,
    "mosaic": mosaic,
    "masked_tile": masked_tile,
    "vignetted": vignetted,
    "moc": chevron,  # a non-convex field, stored as its order-10 MOC (see loader)
}

WEIGHTS = {
    "beam": 3, "tile": 2, "acs": 3, "chevron": 2, "uvis": 3, "nircam": 2,
    "coronagraph": 1, "annulus": 1, "mosaic": 1, "masked_tile": 1, "vignetted": 1, "moc": 1,
}

# Deep fields where the synthetic catalogue is crowded: footprints cluster there too.
FIELDS = [(53.16, -27.80, 0.6), (150.10, 2.20, 0.6), (83.90, -5.40, 0.8), (266.40, -29.20, 1.0), (210.80, 54.35, 0.6)]

HEROES = [
    # obs_id, kind, label, STC-S
    ("HERO-UVIS", "uvis", "Two CCDs either side of a gap",
     "UNION ICRS (POLYGON 53.10 -27.85 53.14 -27.85 53.14 -27.81 53.10 -27.81 "
     "POLYGON 53.15 -27.85 53.19 -27.85 53.19 -27.81 53.15 -27.81)"),
    ("HERO-CORO", "coronagraph", "Coronagraph: field less its occulting mask",
     "DIFFERENCE ICRS (BOX 150.0 2.2 0.05 0.05 CIRCLE 150.0 2.2 0.004)"),
    ("HERO-BEAM", "beam", "A wide radio beam over COSMOS", "CIRCLE ICRS 150.06 2.24 0.12"),
    ("HERO-MOSAIC", "mosaic", "Three overlapping beams (a mosaic)",
     "UNION ICRS (CIRCLE 83.6 -5.4 0.25 CIRCLE 83.95 -5.4 0.25 CIRCLE 84.3 -5.4 0.25)"),
    ("HERO-NIRCAM", "nircam", "Eight detectors in two modules", None),
    ("HERO-ANNULUS", "annulus", "An annulus round the Galactic centre",
     "DIFFERENCE ICRS (CIRCLE 266.4 -28.9 0.5 CIRCLE 266.4 -28.9 0.3)"),
    ("HERO-MASKED", "masked_tile", "Survey tile less bright-star masks",
     "DIFFERENCE ICRS (BOX 266.4 -29.9 0.6 0.6 UNION (CIRCLE 266.3 -29.8 0.06 "
     "CIRCLE 266.55 -30.05 0.08 CIRCLE 266.35 -30.1 0.05))"),
    ("HERO-VIGNETTED", "vignetted", "Square detector through a round aperture",
     "INTERSECTION ICRS (BOX 83.9 -5.9 0.3 0.3 CIRCLE 83.9 -5.9 0.18)"),
    ("HERO-MOC", "moc", "A footprint delivered as a MOC (order 10)",
     "POLYGON ICRS 150.3 2.0 150.5 2.0 150.5 2.35 150.42 2.35 150.42 2.08 150.3 2.08"),
]


def generate(n: int, seed: int = 7) -> list[tuple[str, str, str, str]]:
    """Return (obs_id, kind, label, stcs) for the heroes plus n random footprints."""
    rng = random.Random(seed)
    out = []
    for obs_id, kind, label, stcs in HEROES:
        if stcs is None:  # NIRCam hero: built at a fixed place and angle
            stcs = nircam(53.30, -27.70, rng, pa=20)
        out.append((obs_id, kind, label, stcs))
    kinds = list(WEIGHTS)
    weights = [WEIGHTS[k] for k in kinds]
    for i in range(n):
        kind = rng.choices(kinds, weights)[0]
        if rng.random() < 0.55:
            fra, fdec, spread = rng.choice(FIELDS)
            ra, dec = offset(fra, fdec, rng.gauss(0, spread), rng.gauss(0, spread))
        else:
            ra, dec = rng.uniform(0, 360), math.degrees(math.asin(rng.uniform(-0.97, 0.97)))
        out.append((f"OBS-{i + 1:05d}", kind, kind.replace("_", " "), KINDS[kind](ra, dec, rng)))
    return out
