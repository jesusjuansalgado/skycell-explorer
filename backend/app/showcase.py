"""Representative queries, each written for every engine as an archive would write it.

`sql[engine]` is None where the engine has no way to express the question; `notes[engine]`
says why, or what the spelling gives up. Engines:

  skycell          ADQL as written (skycell plans it directly)
  pgsphere         pgSphere, s_region kept as one convex spoly per observation (the usual ObsCore setup)
  pgsphere_pieces  pgSphere, one row per detector / mask, booleans spelled out in SQL
  q3c              Q3C
"""

from __future__ import annotations

from functools import lru_cache

from .db import scalar

ENGINES = {
    "skycell": "skycell",
    "pgsphere": "pgSphere",
    "pgsphere_pieces": "pgSphere · per-detector rows",
    "q3c": "Q3C",
}

# The database search_path each engine key runs under.
ENGINE_DB = {"skycell": "skycell", "pgsphere": "pgsphere", "pgsphere_pieces": "pgsphere", "q3c": "q3c"}

P = "spoint(radians({ra}), radians({dec}))"

MASKED_BOX = "266.052888,-30.2, 266.747111,-30.2, 266.745027,-29.599999, 266.054972,-29.599999"
MASKED_BOX_SPOLY = "{(266.052888d,-30.2d),(266.747111d,-30.2d),(266.745027d,-29.599999d),(266.054972d,-29.599999d)}"
U_POLY = "53.05,-27.95, 53.35,-27.95, 53.35,-27.65, 53.27,-27.65, 53.27,-27.87, 53.13,-27.87, 53.13,-27.65, 53.05,-27.65"
U_SPOLY = "{" + ",".join(
    f"({a.strip()}d,{b.strip()}d)" for a, b in zip(U_POLY.split(",")[0::2], U_POLY.split(",")[1::2])
) + "}"
GAP_FIELD = "53.142,-27.84, 53.148,-27.84, 53.145,-27.82"
GAP_SPOLY = "{(53.142d,-27.84d),(53.148d,-27.84d),(53.145d,-27.82d)}"
MOC_SHAPE = "POLYGON ICRS 266.9 -28.3 267.3 -28.3 267.3 -27.9 267.15 -27.9 267.15 -28.15 266.9 -28.15"


@lru_cache(maxsize=1)
def _moc() -> str:
    return scalar("SELECT skycell_moc(%s::skyregion, 10)", (MOC_SHAPE,))


def _pieces_point(ra: float, dec: float) -> str:
    p = P.format(ra=ra, dec=dec)
    return f"""-- every detector that holds the point ...
SELECT obs_id FROM region_pieces WHERE role = 'add' AND poly @> {p}
UNION
SELECT obs_id FROM region_pieces WHERE role = 'add' AND circ @> {p}
-- ... less the observations whose mask hides it
EXCEPT (
  SELECT obs_id FROM region_pieces WHERE role = 'sub' AND poly @> {p}
  UNION
  SELECT obs_id FROM region_pieces WHERE role = 'sub' AND circ @> {p})"""


SHOWCASES: list[dict] = [
    # ------------------------------------------------------------------ baseline
    {
        "id": "cone",
        "category": "Baseline: what every index does",
        "title": "Cone search",
        "summary": "Sources within 3° of l = 30°, b = 0° on the Galactic plane: smooth density, about 3,000 sources.",
        "why": "All three engines answer it. skycell plans ADQL's CONTAINS(POINT, CIRCLE) = 1 "
               "as written, through its own SkycellCone scan, with a covering chosen by cost from the "
               "local density. On cones of a few hundred rows skycell and pgSphere tie (about 0.1 ms) "
               "on this 1M-row catalogue; Q3C is slower at every size.",
        "focus": [281.52, -2.61, 7.0],
        "sql": {
            "skycell": "SELECT id, ra, dec, mag FROM sources\n"
                       "WHERE 1 = CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', 281.52, -2.61, 3))",
            "pgsphere": "SELECT id, ra, dec, mag FROM sources\n"
                        "WHERE pos <@ scircle(spoint(radians(281.52), radians(-2.61)), radians(3))",
            "q3c": "SELECT id, ra, dec, mag FROM sources\nWHERE q3c_radial_query(ra, dec, 281.52, -2.61, 3)",
        },
        "notes": {},
    },
    {
        "id": "xmatch",
        "category": "Baseline: what every index does",
        "title": "Cross-match two catalogues (1″)",
        "summary": "Every target matched to the catalogue sources within 1 arcsecond.",
        "why": "Q3C's speciality. skycell writes it as ADQL's CONTAINS with a per-row CIRCLE (or "
               "skycell_join, Q3C's own argument list) and runs one parameterised SkycellCone probe "
               "per target.",
        "focus": [53.2, -27.8, 1.5],
        "sql": {
            "skycell": "SELECT t.id AS target_id, s.id, s.ra, s.dec,\n"
                       "       DISTANCE(POINT('ICRS', t.ra, t.dec), POINT('ICRS', s.ra, s.dec)) * 3600 AS sep_arcsec\n"
                       "FROM targets t\nJOIN sources s\n"
                       "  ON 1 = CONTAINS(POINT('ICRS', s.ra, s.dec), CIRCLE('ICRS', t.ra, t.dec, 1.0/3600))",
            "pgsphere": "SELECT t.id AS target_id, s.id, s.ra, s.dec,\n"
                        "       degrees(s.pos <-> t.pos) * 3600 AS sep_arcsec\n"
                        "FROM targets t\nJOIN sources s ON s.pos <@ scircle(t.pos, radians(1.0/3600))",
            "q3c": "SELECT t.id AS target_id, s.id, s.ra, s.dec,\n"
                   "       q3c_dist(t.ra, t.dec, s.ra, s.dec) * 3600 AS sep_arcsec\n"
                   "FROM targets t\nJOIN sources s ON q3c_join(t.ra, t.dec, s.ra, s.dec, 1.0/3600)",
        },
        "notes": {},
    },
    {
        "id": "xmatch_distance",
        "category": "Baseline: what every index does",
        "title": "Cross-match written with DISTANCE",
        "summary": "The 1″ cross-match written as ADQL users often write it, DISTANCE(…) < r, for the "
                   "14 targets in a 9′ field in Orion.",
        "why": "skycell plans DISTANCE(p1, p2) < r as a cone round each target (SkycellCone) and keeps the "
               "comparison as the exact test. To pgSphere and Q3C a distance compared with a number is not "
               "an operator their indexes serve, so every target is compared with every source: 1M "
               "comparisons per target, about 10 minutes for all 5,000 targets. Write 1./3600, not 1/3600: "
               "in SQL that is integer division and equals 0.",
        "focus": [83.82, -5.39, 0.3],
        "repeats": 1,
        "sql": {
            "skycell": "SELECT t.id AS target_id, c.id, c.ra, c.dec,\n"
                       "       DISTANCE(POINT('ICRS', t.ra, t.dec), POINT('ICRS', c.ra, c.dec)) * 3600 AS sep_arcsec\n"
                       "FROM targets t\nJOIN sources c\n"
                       "  ON DISTANCE(POINT('ICRS', c.ra, c.dec), POINT('ICRS', t.ra, t.dec)) < 1./3600\n"
                       "WHERE 1 = CONTAINS(POINT('ICRS', t.ra, t.dec), CIRCLE('ICRS', 83.82, -5.39, 0.15))",
            "pgsphere": "SELECT t.id AS target_id, c.id, c.ra, c.dec,\n"
                        "       degrees(c.pos <-> t.pos) * 3600 AS sep_arcsec\n"
                        "FROM targets t\nJOIN sources c ON (c.pos <-> t.pos) < radians(1./3600)\n"
                        "WHERE t.pos <@ scircle(spoint(radians(83.82), radians(-5.39)), radians(0.15))",
            "q3c": "SELECT t.id AS target_id, c.id, c.ra, c.dec,\n"
                   "       q3c_dist(t.ra, t.dec, c.ra, c.dec) * 3600 AS sep_arcsec\n"
                   "FROM targets t\nJOIN sources c ON q3c_dist(c.ra, c.dec, t.ra, t.dec) < 1./3600\n"
                   "WHERE q3c_radial_query(t.ra, t.dec, 83.82, -5.39, 0.15)",
        },
        "notes": {
            "pgsphere": "Not indexed: a distance compared with a number. Written as c.pos <@ scircle(t.pos, r) "
                        "the GiST index serves it (about 0.14 s for all 5,000 targets).",
            "q3c": "What the reference ADQL translator emits for DISTANCE < r; q3c_dist is a plain function. "
                   "q3c_join(…) AND q3c_dist(…) < r gives the same pairs through the index (about 0.3 s for all 5,000).",
        },
    },
    {
        "id": "knn",
        "category": "Baseline: what every index does",
        "title": "The 50 nearest sources",
        "summary": "ADQL's TOP 50 … ORDER BY DISTANCE, around a point in Orion.",
        "why": "skycell answers ORDER BY DISTANCE … LIMIT from the same cell index (SkycellNearest). "
               "pgSphere needs its GiST KNN ordering. Q3C has no nearest-neighbour ordering: the "
               "query sorts the whole table.",
        "focus": [83.9, -5.4, 1.0],
        "sql": {
            "skycell": "SELECT id, ra, dec, mag,\n"
                       "       DISTANCE(POINT('ICRS', ra, dec), POINT('ICRS', 83.82, -5.39)) AS dist\n"
                       "FROM sources ORDER BY dist LIMIT 50",
            "pgsphere": "SELECT id, ra, dec, mag,\n"
                        "       degrees(pos <-> spoint(radians(83.82), radians(-5.39))) AS dist\n"
                        "FROM sources ORDER BY pos <-> spoint(radians(83.82), radians(-5.39)) LIMIT 50",
            "q3c": "SELECT id, ra, dec, mag, q3c_dist(ra, dec, 83.82, -5.39) AS dist\n"
                   "FROM sources ORDER BY dist LIMIT 50",
        },
        "notes": {"q3c": "Q3C cannot order by distance from its index: this is a sequential scan and a sort "
                         "of the whole catalogue. The usual work-around is to guess a radius first."},
    },
    # ------------------------------------------------------------------ polygons
    {
        "id": "convex",
        "category": "Polygons",
        "title": "Convex polygon",
        "summary": "Sources inside a quadrilateral round the Galactic-centre tile.",
        "why": "skycell covers the polygon by cost like any region and reads it with the same custom scan "
               "(README: 4.3–4.8× faster than pgSphere).",
        "focus": [266.4, -29.9, 1.2],
        "sql": {
            "skycell": f"SELECT id, ra, dec, mag FROM sources\n"
                       f"WHERE 1 = CONTAINS(POINT('ICRS', ra, dec), POLYGON('ICRS', {MASKED_BOX}))",
            "pgsphere": f"SELECT id, ra, dec, mag FROM sources\nWHERE pos <@ spoly '{MASKED_BOX_SPOLY}'",
            "q3c": f"SELECT id, ra, dec, mag FROM sources\n"
                   f"WHERE q3c_poly_query(ra, dec, ARRAY[{MASKED_BOX}])",
        },
        "notes": {},
    },
    {
        "id": "nonconvex",
        "category": "Polygons",
        "title": "Non-convex polygon (a U)",
        "summary": "Sources inside a U-shaped field in the deep field.",
        "why": "All three agree on the rows; skycell's covering follows the U's notch instead of its "
               "bounding box, so it reads fewer rows (README: 3.4–7.7× faster than pgSphere).",
        "focus": [53.2, -27.8, 0.7],
        "sql": {
            "skycell": f"SELECT id, ra, dec, mag FROM sources\n"
                       f"WHERE 1 = CONTAINS(POINT('ICRS', ra, dec),\n  POLYGON('ICRS', {U_POLY}))",
            "pgsphere": f"SELECT id, ra, dec, mag FROM sources\nWHERE pos <@ spoly '{U_SPOLY}'",
            "q3c": f"SELECT id, ra, dec, mag FROM sources\nWHERE q3c_poly_query(ra, dec, ARRAY[{U_POLY}])",
        },
        "notes": {},
    },
    # ------------------------------------------------------------------ composites as search regions
    {
        "id": "annulus",
        "category": "Composite search regions",
        "title": "Annulus",
        "summary": "Sources between 18′ and 30′ from the Galactic centre: one REGION in STC-S.",
        "why": "skycell reads any STC-S region (UNION, INTERSECTION, DIFFERENCE, NOT, MOC) as one region "
               "with one covering. The others must spell the shape as a boolean of predicates, and the "
               "ADQL translator for pgSphere refuses REGION() altogether.",
        "focus": [266.4, -28.9, 2.0],
        "sql": {
            "skycell": "SELECT id, ra, dec, mag FROM sources\nWHERE 1 = CONTAINS(POINT('ICRS', ra, dec),\n"
                       "  REGION('DIFFERENCE ICRS (CIRCLE 266.4 -28.9 0.5 CIRCLE 266.4 -28.9 0.3)'))",
            "pgsphere": "SELECT id, ra, dec, mag FROM sources\n"
                        "WHERE pos <@ scircle(spoint(radians(266.4), radians(-28.9)), radians(0.5))\n"
                        "  AND NOT pos <@ scircle(spoint(radians(266.4), radians(-28.9)), radians(0.3))",
            "q3c": "SELECT id, ra, dec, mag FROM sources\n"
                   "WHERE q3c_radial_query(ra, dec, 266.4, -28.9, 0.5)\n"
                   "  AND NOT q3c_radial_query(ra, dec, 266.4, -28.9, 0.3)",
        },
        "notes": {"pgsphere": "Hand-written boolean: the index reads the whole outer disc, the hole included.",
                  "q3c": "Hand-written boolean: the index reads the whole outer disc, the hole included."},
    },
    {
        "id": "masked",
        "category": "Composite search regions",
        "title": "Survey field less bright-star masks",
        "summary": "A 0.6° field with three bright stars masked out.",
        "why": "A DIFFERENCE of a box and a UNION of circles is one region for skycell, covered once. The "
               "others need one predicate per mask, and the planner sees them as unrelated filters.",
        "focus": [266.4, -29.9, 1.2],
        "sql": {
            "skycell": "SELECT id, ra, dec, mag FROM sources\nWHERE 1 = CONTAINS(POINT('ICRS', ra, dec), REGION(\n"
                       "  'DIFFERENCE ICRS (BOX 266.4 -29.9 0.6 0.6\n"
                       "     UNION (CIRCLE 266.3 -29.8 0.06 CIRCLE 266.55 -30.05 0.08 CIRCLE 266.35 -30.1 0.05))'))",
            "pgsphere": f"SELECT id, ra, dec, mag FROM sources\nWHERE pos <@ spoly '{MASKED_BOX_SPOLY}'\n"
                        "  AND NOT pos <@ scircle(spoint(radians(266.3),  radians(-29.8)),  radians(0.06))\n"
                        "  AND NOT pos <@ scircle(spoint(radians(266.55), radians(-30.05)), radians(0.08))\n"
                        "  AND NOT pos <@ scircle(spoint(radians(266.35), radians(-30.1)),  radians(0.05))",
            "q3c": f"SELECT id, ra, dec, mag FROM sources\nWHERE q3c_poly_query(ra, dec, ARRAY[{MASKED_BOX}])\n"
                   "  AND NOT q3c_radial_query(ra, dec, 266.3,  -29.8,  0.06)\n"
                   "  AND NOT q3c_radial_query(ra, dec, 266.55, -30.05, 0.08)\n"
                   "  AND NOT q3c_radial_query(ra, dec, 266.35, -30.1,  0.05)",
        },
        "notes": {},
    },
    {
        "id": "or_fold",
        "category": "Composite search regions",
        "title": "Five circles joined by OR",
        "summary": "Five fields written as five CONTAINS joined by OR.",
        "why": "skycell folds a boolean of constant regions on one position into one composite at plan "
               "time: one covering, one scan. The others get one index scan per circle, merged by a "
               "BitmapOr (README: 0.29× the unfolded time).",
        "focus": [83.9, -5.4, 1.6],
        "sql": {
            "skycell": "SELECT id, ra, dec, mag FROM sources WHERE\n" + "\n   OR ".join(
                f"1 = CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', {ra}, {dec}, 0.12))"
                for ra, dec in [(83.6, -5.4), (83.8, -5.2), (84.0, -5.4), (84.2, -5.6), (83.8, -5.65)]),
            "pgsphere": "SELECT id, ra, dec, mag FROM sources WHERE\n" + "\n   OR ".join(
                f"pos <@ scircle(spoint(radians({ra}), radians({dec})), radians(0.12))"
                for ra, dec in [(83.6, -5.4), (83.8, -5.2), (84.0, -5.4), (84.2, -5.6), (83.8, -5.65)]),
            "q3c": "SELECT id, ra, dec, mag FROM sources WHERE\n" + "\n   OR ".join(
                f"q3c_radial_query(ra, dec, {ra}, {dec}, 0.12)"
                for ra, dec in [(83.6, -5.4), (83.8, -5.2), (84.0, -5.4), (84.2, -5.6), (83.8, -5.65)]),
        },
        "notes": {},
    },
    {
        "id": "moc",
        "category": "Composite search regions",
        "title": "A MOC as the search region",
        "summary": "Sources inside an order-10 MOC (as MOCPy, Aladin or the CDS MOC server write it).",
        "why": "A MOC is its own covering for skycell: the cells are order-29 key ranges of the same "
               "index. pgSphere's smoc answers the test, but no index serves it, so every row is "
               "tested. Q3C has no MOC type.",
        "focus": [267.1, -28.1, 0.9],
        "sql": {
            "skycell": "SELECT id, ra, dec, mag FROM sources\n"
                       "WHERE 1 = CONTAINS(POINT('ICRS', ra, dec), REGION('MOC {moc}'))",
            "pgsphere": "SELECT id, ra, dec, mag FROM sources\nWHERE pos <@ smoc('{moc}')",
            "q3c": None,
        },
        "notes": {"pgsphere": "smoc containment is not indexable for a point column: sequential scan.",
                  "q3c": "Q3C has no MOC type and no way to search one."},
    },
    # ------------------------------------------------------------------ stored footprints
    {
        "id": "obs_point",
        "category": "Stored footprints (ObsCore s_region)",
        "title": "Which observations saw this source?",
        "summary": "Footprints containing the star at (150.0, 2.2), which sits under a coronagraph mask.",
        "why": "skycell stores the real footprint (field less its mask) in one skyregion column under "
               "one GiST index, so the coronagraph is rightly left out. A pgSphere hull claims it saw the "
               "star; per-detector rows get it right only with a UNION … EXCEPT of four sub-queries.",
        "focus": [150.0, 2.2, 0.35],
        "key": "obs_id",
        "sql": {
            "skycell": "SELECT obs_id, kind, label FROM regions\n"
                       "WHERE 1 = CONTAINS(POINT('ICRS', 150.0, 2.2), s_region)",
            "pgsphere": "SELECT obs_id, kind FROM regions\n"
                        "WHERE s_region @> spoint(radians(150.0), radians(2.2))",
            "pgsphere_pieces": _pieces_point(150.0, 2.2),
            "q3c": None,
        },
        "notes": {"pgsphere": "One convex spoly per observation cannot hold a hole: the masked star is reported as seen.",
                  "pgsphere_pieces": "Correct here, but INTERSECTION, NOT and MOC footprints cannot be stored as pieces at all.",
                  "q3c": "Q3C indexes points only: it has no type for a stored footprint."},
    },
    {
        "id": "obs_gap",
        "category": "Stored footprints (ObsCore s_region)",
        "title": "Observations meeting a field in a CCD gap",
        "summary": "A small triangle that falls exactly in the gap between two UVIS detectors.",
        "why": "The archive's everyday question (INTERSECTS(s_region, field) = 1). skycell knows the "
               "exposure has a gap and returns nothing; a hull round both CCDs returns the "
               "observation although no pixel saw the field (README: 0.04× pgSphere's time with "
               "per-detector rows).",
        "focus": [53.145, -27.83, 0.12],
        "key": "obs_id",
        "sql": {
            "skycell": "SELECT obs_id, kind, label FROM regions\n"
                       f"WHERE 1 = INTERSECTS(s_region, POLYGON('ICRS', {GAP_FIELD}))",
            "pgsphere": f"SELECT obs_id, kind FROM regions\nWHERE s_region && spoly '{GAP_SPOLY}'",
            "pgsphere_pieces": f"SELECT obs_id FROM region_pieces WHERE role = 'add' AND poly && spoly '{GAP_SPOLY}'\n"
                               f"UNION\nSELECT obs_id FROM region_pieces WHERE role = 'add' AND circ && spoly '{GAP_SPOLY}'\n"
                               f"EXCEPT  -- a mask that hides the whole field\n"
                               f"SELECT obs_id FROM region_pieces WHERE role = 'sub' AND circ @> spoly '{GAP_SPOLY}'",
            "q3c": None,
        },
        "notes": {"pgsphere": "The hull spans the gap: a false positive.",
                  "q3c": "Q3C has no region type."},
    },
    {
        "id": "obs_contains",
        "category": "Stored footprints (ObsCore s_region)",
        "title": "Observations wholly containing a search circle",
        "summary": "A 6′ circle that lies inside a three-beam mosaic, across two of its beams.",
        "why": "Region-in-region containment against composite footprints: skycell decides it on the "
               "union. Per-detector rows can only test one piece at a time, so a field covered jointly "
               "by two beams is missed; hulls accept fields that fall outside every beam.",
        "focus": [83.95, -5.4, 1.3],
        "key": "obs_id",
        "sql": {
            "skycell": "SELECT obs_id, kind, label FROM regions\n"
                       "WHERE 1 = CONTAINS(CIRCLE('ICRS', 83.775, -5.4, 0.1), s_region)",
            "pgsphere": "SELECT obs_id, kind FROM regions\n"
                        "WHERE s_region @> scircle(spoint(radians(83.775), radians(-5.4)), radians(0.1))",
            "pgsphere_pieces": "SELECT obs_id FROM region_pieces WHERE role = 'add'\n"
                               "  AND (poly @> scircle(spoint(radians(83.775), radians(-5.4)), radians(0.1))\n"
                               "    OR circ @> scircle(spoint(radians(83.775), radians(-5.4)), radians(0.1)))\n"
                               "EXCEPT\nSELECT obs_id FROM region_pieces WHERE role = 'sub'\n"
                               "  AND (poly && scircle(spoint(radians(83.775), radians(-5.4)), radians(0.1))\n"
                               "    OR circ && scircle(spoint(radians(83.775), radians(-5.4)), radians(0.1)))",
            "q3c": None,
        },
        "notes": {"pgsphere_pieces": "No single beam holds the circle, so the mosaic is missed.",
                  "q3c": "Q3C has no region type."},
    },
    {
        "id": "obs_sources",
        "category": "Stored footprints (ObsCore s_region)",
        "title": "Catalogue sources on an observation's detectors",
        "summary": "Join the catalogue to the stored eight-detector NIRCam-like footprint.",
        "why": "The stored footprint becomes the search region on the catalogue's cell index, covered as "
               "the join runs. Sources falling in the gaps between detectors are not returned. With a "
               "hull, every gap source comes back too.",
        "focus": [53.27, -27.71, 0.12],
        "sql": {
            "skycell": "SELECT s.id, s.ra, s.dec, s.mag\nFROM regions r\n"
                       "JOIN sources s ON 1 = CONTAINS(POINT('ICRS', s.ra, s.dec), r.s_region)\n"
                       "WHERE r.obs_id = 'HERO-NIRCAM'",
            "pgsphere": "SELECT s.id, s.ra, s.dec, s.mag\nFROM regions r\n"
                        "JOIN sources s ON s.pos <@ r.s_region\nWHERE r.obs_id = 'HERO-NIRCAM'",
            "pgsphere_pieces": "SELECT DISTINCT s.id, s.ra, s.dec, s.mag\nFROM region_pieces p\n"
                               "JOIN sources s ON s.pos <@ p.poly\n"
                               "WHERE p.obs_id = 'HERO-NIRCAM' AND p.role = 'add'",
            "q3c": None,
        },
        "notes": {"pgsphere": "The hull covers the gaps: extra sources.",
                  "q3c": "Q3C can only test a constant polygon (q3c_poly_query); it cannot read a stored footprint."},
    },
    {
        "id": "obs_area",
        "category": "Stored footprints (ObsCore s_region)",
        "title": "The sky each observation really exposed",
        "summary": "AREA of the hero footprints: gaps, masks and overlaps accounted for.",
        "why": "skycell computes the AREA of a composite exactly, from its set operations and its "
               "boundary, in microseconds; only a MOC among overlapping pieces, or a region larger than "
               "a hemisphere, is integrated over cells (to 2·10⁻⁴). A hull overstates every footprint "
               "with gaps or holes; summing pieces double-counts overlapping beams.",
        "focus": None,
        "key": "obs_id",
        "sql": {
            "skycell": "SELECT obs_id, kind, round((AREA(s_region) * 3600)::numeric, 3) AS area_arcmin2\n"
                       "FROM regions WHERE obs_id LIKE 'HERO-%' ORDER BY obs_id",
            "pgsphere": "SELECT obs_id, kind, round((area(s_region) * (180/pi())^2 * 3600)::numeric, 3) AS area_arcmin2\n"
                        "FROM regions WHERE obs_id LIKE 'HERO-%' ORDER BY obs_id",
            "pgsphere_pieces": "SELECT obs_id, round(sum(CASE role WHEN 'add' THEN 1 ELSE -1 END *\n"
                               "  coalesce(area(poly), area(circ)) * (180/pi())^2 * 3600)::numeric, 3) AS area_arcmin2\n"
                               "FROM region_pieces WHERE obs_id LIKE 'HERO-%' GROUP BY obs_id ORDER BY obs_id",
            "q3c": None,
        },
        "notes": {
                  "pgsphere": "Area of the convex hull, not of the detectors.",
                  "pgsphere_pieces": "Overlapping beams are counted twice; INTERSECTION/MOC footprints are missing.",
                  "q3c": "Q3C has no region type."},
    },
    # ------------------------------------------------------------------ statistics
    {
        "id": "estimate",
        "category": "Sky statistics",
        "title": "How many sources in a 3° view?",
        "summary": "A count for a zoomed-out sky view, without reading a row.",
        "why": "skycell's key is an equal-area HEALPix cell, so the planner's ANALYZE histogram is a "
               "density map: skycell_count_estimate integrates it over any region in a fraction of a "
               "millisecond. The others must count.",
        "focus": [266.4, -29.2, 8.0],
        "sql": {
            "skycell": "SELECT round(skycell_count_estimate('sc.sources',\n"
                       "         CIRCLE('ICRS', 266.4, -29.2, 3))) AS sources_estimate",
            "pgsphere": "SELECT count(*) AS sources_exact FROM sources\n"
                        "WHERE pos <@ scircle(spoint(radians(266.4), radians(-29.2)), radians(3))",
            "q3c": "SELECT count(*) AS sources_exact FROM sources\n"
                   "WHERE q3c_radial_query(ra, dec, 266.4, -29.2, 3)",
        },
        "notes": {"skycell": "An estimate from the planner's statistics, not a count: here within about 3% of the exact count (next showcase)."},
    },
    {
        "id": "count_exact",
        "category": "Sky statistics",
        "title": "How many sources in a 3° view, exactly?",
        "summary": "The same 3° view as the estimate, counted row by row on every engine.",
        "why": "When the number must be exact, skycell counts like the others: COUNT(*) over ADQL's "
               "CONTAINS, planned as its SkycellCone scan. On a plain cone the three engines tie, "
               "a few milliseconds for about 63,000 rows, and agree to the row. Compare with the "
               "estimate above: within a few per cent, in a fraction of a millisecond, and its cost "
               "does not grow with the number of rows.",
        "focus": [266.4, -29.2, 8.0],
        "sql": {
            "skycell": "SELECT count(*) AS sources_exact FROM sources\n"
                       "WHERE 1 = CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', 266.4, -29.2, 3))",
            "pgsphere": "SELECT count(*) AS sources_exact FROM sources\n"
                        "WHERE pos <@ scircle(spoint(radians(266.4), radians(-29.2)), radians(3))",
            "q3c": "SELECT count(*) AS sources_exact FROM sources\n"
                   "WHERE q3c_radial_query(ra, dec, 266.4, -29.2, 3)",
        },
        "notes": {},
    },
]


def get_all() -> list[dict]:
    moc = None
    out = []
    for s in SHOWCASES:
        s = {**s, "sql": dict(s["sql"])}
        for k, v in s["sql"].items():
            if v and "{moc}" in v:
                moc = moc or _moc()
                s["sql"][k] = v.replace("{moc}", moc)
        out.append(s)
    return out
