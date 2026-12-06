"""Load catalogues and footprints into both schemas, each indexed the way its engine wants.

sc.sources      heap in skycell cell order, B-tree on skycell_ang2cell(ra, dec)
sc.targets      the same (a second catalogue, for cross-matches)
sc.regions      one skyregion per observation (composites included), GiST

legacy.sources  heap in Q3C order, B-tree on q3c_ang2ipix(ra, dec) + GiST on spoint
legacy.targets  the same
legacy.regions  one convex spoly per observation (the hull an ObsCore s_region keeps), GiST
legacy.region_pieces  one row per detector (role 'add') or mask (role 'sub'), where the
                footprint can be written that way at all, GiST on scircle and spoly
"""

from __future__ import annotations

import csv
import io
import random
import time

from . import footprints, stcs
from .db import conn

CLUSTER_FIELDS = [
    # ra, dec, sigma (deg), share of the catalogue
    (53.16, -27.80, 0.15, 0.05),   # a deep field (CDFS-like): UVIS + NIRCam heroes
    (150.10, 2.20, 0.12, 0.04),    # COSMOS-like: coronagraph + beam heroes
    (83.95, -5.40, 0.35, 0.05),    # Orion-like: mosaic hero
    (266.40, -29.20, 0.60, 0.06),  # Galactic centre: annulus + masked heroes
    (210.80, 54.35, 0.30, 0.02),
]


def _components(n: int, seed: int) -> list[tuple[str, int]]:
    """SQL fragments that each produce part of the synthetic catalogue."""
    rng = random.Random(seed)
    parts: list[tuple[str, int]] = []
    used = 0
    gauss = "sqrt(-2*ln(1-random()))*cos(2*pi()*random())"
    clusters = list(CLUSTER_FIELDS) + [
        (rng.uniform(0, 360), rng.uniform(-70, 70), rng.uniform(0.05, 0.8), 0.006) for _ in range(30)
    ]
    for ra0, dec0, sig, share in clusters:
        k = int(n * share)
        used += k
        parts.append((
            f"SELECT {ra0} + {sig}*{gauss}/cos(radians({dec0})) AS ra, {dec0} + {sig}*{gauss} AS dec "
            f"FROM generate_series(1, {k})", k))
    k_plane = int(n * 0.40)
    used += k_plane
    parts.append((
        "SELECT ext_skycell.coord1(p) AS ra, ext_skycell.coord2(p) AS dec FROM ("
        f"SELECT ext_skycell.gal2icrs(ext_skycell.skycell_point(360*random(), 4*{gauss})) AS p "
        f"FROM generate_series(1, {k_plane})) g", k_plane))
    parts.append(("SELECT 360*random() AS ra, degrees(asin(2*random()-1)) AS dec "
                  f"FROM generate_series(1, {n - used})", n - used))
    return parts


def generate_catalogue(n: int = 1_000_000, seed: int = 42, n_targets: int = 5_000) -> dict:
    t0 = time.perf_counter()
    union = " UNION ALL ".join(f"({sql})" for sql, _ in _components(n, seed))
    with conn() as c:
        c.execute(f"SELECT setseed({(seed % 1000) / 1000.0})")
        c.execute("DROP TABLE IF EXISTS public.staging_sources")
        c.execute(
            "CREATE UNLOGGED TABLE public.staging_sources AS "
            "SELECT row_number() OVER () AS id, "
            "       ra - 360*floor(ra/360) AS ra, greatest(-89.9999, least(89.9999, dec)) AS dec, "
            "       (14 + 7*sqrt(random()))::real AS mag "
            f"FROM ({union}) u"
        )
    _build_catalogue()
    generate_targets(n_targets, seed)
    return {"sources": n, "targets": n_targets, "seconds": round(time.perf_counter() - t0, 1)}


def load_catalogue_csv(data: bytes) -> dict:
    """A CSV with ra/dec columns (any case; raj2000/dej2000 too), optional id and mag."""
    t0 = time.perf_counter()
    text = data.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    fields = {f.lower().strip(): f for f in reader.fieldnames or []}
    pick = lambda *names: next((fields[n] for n in names if n in fields), None)  # noqa: E731
    fra, fdec = pick("ra", "raj2000", "ra_icrs", "alpha"), pick("dec", "dej2000", "de", "dec_icrs", "delta")
    fid, fmag = pick("id", "source_id", "objid", "name"), pick("mag", "phot_g_mean_mag", "gmag", "vmag")
    if not fra or not fdec:
        raise ValueError("the CSV needs 'ra' and 'dec' columns (degrees, ICRS)")
    n = 0
    with conn() as c:
        c.execute("DROP TABLE IF EXISTS public.staging_sources")
        c.execute("CREATE UNLOGGED TABLE public.staging_sources (id bigint, ra float8, dec float8, mag real)")
        with c.cursor().copy("COPY public.staging_sources (id, ra, dec, mag) FROM STDIN") as cp:
            for i, row in enumerate(reader, 1):
                try:
                    ra, dec = float(row[fra]), float(row[fdec])
                except (TypeError, ValueError):
                    continue
                ident = row.get(fid) if fid else None
                ident = int(ident) if ident and str(ident).lstrip("-").isdigit() else i
                mag = row.get(fmag) if fmag else None
                try:
                    mag = float(mag) if mag not in (None, "") else None
                except ValueError:
                    mag = None
                cp.write_row((ident, ra % 360.0, max(-90.0, min(90.0, dec)), mag))
                n += 1
    _build_catalogue()
    generate_targets(min(5_000, max(100, n // 100)), 1)
    return {"sources": n, "seconds": round(time.perf_counter() - t0, 1)}


def _build_catalogue() -> None:
    with conn() as c:
        c.execute("DROP TABLE IF EXISTS sc.sources")
        c.execute(
            "CREATE TABLE sc.sources AS SELECT id, ra, dec, mag FROM public.staging_sources "
            "ORDER BY ext_skycell.skycell_ang2cell(ra, dec)"
        )
        c.execute("CREATE INDEX sources_cell_idx ON sc.sources (ext_skycell.skycell_ang2cell(ra, dec))")
        c.execute("ALTER INDEX sc.sources_cell_idx ALTER COLUMN 1 SET STATISTICS 1000")
        c.execute("CREATE INDEX ON sc.sources (id)")
        c.execute("VACUUM (ANALYZE) sc.sources")

        c.execute("DROP TABLE IF EXISTS legacy.sources")
        c.execute(
            "CREATE TABLE legacy.sources AS SELECT id, ra, dec, mag, "
            "ext_legacy.spoint(radians(ra), radians(dec)) AS pos FROM public.staging_sources "
            "ORDER BY ext_legacy.q3c_ang2ipix(ra, dec)"
        )
        c.execute("CREATE INDEX sources_q3c_idx ON legacy.sources (ext_legacy.q3c_ang2ipix(ra, dec))")
        c.execute("CREATE INDEX sources_pos_idx ON legacy.sources USING gist (pos)")
        c.execute("CREATE INDEX ON legacy.sources (id)")
        c.execute("VACUUM (ANALYZE) legacy.sources")


def generate_targets(n: int, seed: int = 1) -> None:
    """A second catalogue: 70% are catalogue sources moved by < 0.5", the rest anywhere."""
    with conn() as c:
        c.execute(f"SELECT setseed({(seed % 997) / 1000.0})")
        c.execute("DROP TABLE IF EXISTS public.staging_targets")
        c.execute(
            "CREATE UNLOGGED TABLE public.staging_targets AS "
            "SELECT row_number() OVER () AS id, ra, dec FROM ("
            f"  (SELECT ra + (random()-0.5)/3600/cos(radians(dec)) AS ra, dec + (random()-0.5)/3600 AS dec "
            f"   FROM sc.sources TABLESAMPLE BERNOULLI (100) ORDER BY random() LIMIT {int(n * 0.7)}) "
            "  UNION ALL "
            f"  (SELECT 360*random(), degrees(asin(2*random()-1)) FROM generate_series(1, {n - int(n * 0.7)}))"
            ") t"
        )
        for schema, extra in (("sc", ""), ("legacy", ", ext_legacy.spoint(radians(ra), radians(dec)) AS pos")):
            c.execute(f"DROP TABLE IF EXISTS {schema}.targets")
            c.execute(f"CREATE TABLE {schema}.targets AS SELECT id, ra, dec{extra} FROM public.staging_targets")
        c.execute("CREATE INDEX ON sc.targets (ext_skycell.skycell_ang2cell(ra, dec))")
        c.execute("CREATE INDEX ON legacy.targets (ext_legacy.q3c_ang2ipix(ra, dec))")
        c.execute("CREATE INDEX ON legacy.targets USING gist (pos)")
        c.execute("ANALYZE sc.targets")
        c.execute("ANALYZE legacy.targets")


# ---------------------------------------------------------------- footprints


def generate_regions(n: int = 2_000, seed: int = 7) -> dict:
    return _load_regions(footprints.generate(n, seed))


def load_regions_text(data: bytes) -> dict:
    """One footprint per line: `STC-S`, or `obs_id | STC-S`, or `obs_id | kind | STC-S`."""
    rows = []
    for i, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) == 1:
            rows.append((f"UP-{i:05d}", "uploaded", "uploaded", parts[0]))
        elif len(parts) == 2:
            rows.append((parts[0], "uploaded", "uploaded", parts[1]))
        else:
            rows.append((parts[0], parts[1], parts[1], parts[2]))
    return _load_regions(rows)


def _load_regions(rows: list[tuple[str, str, str, str]]) -> dict:
    t0 = time.perf_counter()
    rejected = []
    with conn() as c:
        c.execute("DROP TABLE IF EXISTS sc.regions")
        c.execute(
            "CREATE TABLE sc.regions (obs_id text PRIMARY KEY, kind text, label text, "
            "s_region ext_skycell.skyregion, source_stcs text)"
        )
        for obs_id, kind, label, text in rows:
            # A MOC footprint is the order-10 MOC of its shape; every other kind is stored exact.
            expr = "ext_skycell.skycell_moc_region(%s::ext_skycell.skyregion, 10)" if kind == "moc" else "%s::ext_skycell.skyregion"
            try:
                with c.transaction():
                    c.execute(
                        f"INSERT INTO sc.regions VALUES (%s, %s, %s, {expr}, %s)",
                        (obs_id, kind, label, text, text),
                    )
            except Exception as e:  # noqa: BLE001 -- report and skip a malformed footprint
                rejected.append({"obs_id": obs_id, "error": str(e).splitlines()[0]})
        c.execute("CREATE INDEX regions_gist ON sc.regions USING gist (s_region)")
        # LIKE 'prefix%' on obs_id: a plain B-tree cannot serve it under a non-C collation.
        c.execute("CREATE INDEX regions_obs_id_prefix ON sc.regions (obs_id text_pattern_ops)")
        c.execute("ANALYZE sc.regions")
        canonical = c.execute("SELECT obs_id, kind, s_region::text, source_stcs FROM sc.regions").fetchall()

        # The pgSphere side: a convex hull per observation, and pieces where possible.
        c.execute("DROP TABLE IF EXISTS legacy.regions")
        c.execute("DROP TABLE IF EXISTS legacy.region_pieces")
        c.execute("CREATE TABLE legacy.regions (obs_id text PRIMARY KEY, kind text, s_region ext_legacy.spoly, exact boolean)")
        c.execute(
            "CREATE TABLE legacy.region_pieces (obs_id text, piece int, role text, "
            "circ ext_legacy.scircle, poly ext_legacy.spoly)"
        )
        hull_rows, piece_rows = [], []
        for obs_id, kind, text, source in canonical:
            node = stcs.parse(source if kind == "moc" else text)
            hull = stcs.convex_hull(stcs.outline_points(node))
            pieces = None if kind == "moc" else stcs.legacy_pieces(node)
            exact = node.kind in ("CIRCLE", "POLYGON", "BOX") and kind != "moc"
            hull_rows.append((obs_id, kind, stcs.spoly_text(hull), exact))
            for k, p in enumerate(pieces or []):
                piece_rows.append((obs_id, k, p["role"], p["circ"], p["poly"]))
        with c.cursor().copy("COPY legacy.regions FROM STDIN") as cp:
            for r in hull_rows:
                cp.write_row(r)
        with c.cursor().copy("COPY legacy.region_pieces FROM STDIN") as cp:
            for r in piece_rows:
                cp.write_row(r)
        c.execute("CREATE INDEX ON legacy.regions USING gist (s_region)")
        c.execute("CREATE INDEX ON legacy.regions (obs_id text_pattern_ops)")
        c.execute("CREATE INDEX ON legacy.region_pieces (obs_id text_pattern_ops)")
        c.execute("CREATE INDEX ON legacy.region_pieces USING gist (circ)")
        c.execute("CREATE INDEX ON legacy.region_pieces USING gist (poly)")
        c.execute("ANALYZE legacy.regions")
        c.execute("ANALYZE legacy.region_pieces")
    return {
        "regions": len(canonical),
        "rejected": rejected[:50],
        "legacy_pieces": len(piece_rows),
        "seconds": round(time.perf_counter() - t0, 1),
    }


def status() -> dict:
    out = {}
    with conn() as c:
        for name in ("sources", "targets", "regions"):
            exists = c.execute("SELECT to_regclass(%s) IS NOT NULL", (f"sc.{name}",)).fetchone()[0]
            out[name] = c.execute(f"SELECT count(*) FROM sc.{name}").fetchone()[0] if exists else 0
        if out["regions"]:
            out["region_kinds"] = dict(c.execute("SELECT kind, count(*) FROM sc.regions GROUP BY 1 ORDER BY 2 DESC").fetchall())
        sizes = {}
        for idx in ("sc.sources_cell_idx", "legacy.sources_q3c_idx", "legacy.sources_pos_idx"):
            if c.execute("SELECT to_regclass(%s) IS NOT NULL", (idx,)).fetchone()[0]:
                sizes[idx] = c.execute("SELECT pg_relation_size(%s::regclass)", (idx,)).fetchone()[0]
        out["index_bytes"] = sizes
    return out
