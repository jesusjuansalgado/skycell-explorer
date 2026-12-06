"""skycell explorer API.

Run:  uv run uvicorn app.main:app --reload --port 8000
"""

from __future__ import annotations

import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import adql_geometry, db, loader, overlay, showcase


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.open_pool()
    yield
    db.pool.close()


app = FastAPI(title="skycell explorer", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"], allow_headers=["*"])

ENGINE_DB = {**showcase.ENGINE_DB, "legacy": "legacy"}


class QueryIn(BaseModel):
    engine: str
    sql: str
    key: str | None = None
    repeats: int = Field(3, ge=1, le=10)


class CompareIn(BaseModel):
    sql: dict[str, str | None]
    key: str | None = None
    repeats: int = Field(3, ge=1, le=10)


class AdqlIn(BaseModel):
    adql: str


class GenerateIn(BaseModel):
    sources: int = Field(1_000_000, ge=10_000, le=10_000_000)
    regions: int = Field(2_000, ge=0, le=50_000)
    seed: int = 42


def _run(engine: str, sql: str, key: str | None, repeats: int) -> dict:
    if engine not in ENGINE_DB:
        raise HTTPException(400, f"unknown engine {engine!r}")
    try:
        return db.run_query(ENGINE_DB[engine], sql, repeats=repeats, key=key)
    except Exception as e:  # noqa: BLE001 -- the SQL is the user's: report the database's error
        return {"engine": engine, "sql": sql, "error": str(e).strip()}


@app.get("/api/status")
def status():
    return loader.status()


@app.post("/api/load/generate")
def load_generate(body: GenerateIn):
    out = {"catalogue": loader.generate_catalogue(body.sources, body.seed)}
    if body.regions:
        out["regions"] = loader.generate_regions(body.regions, body.seed)
    overlay.invalidate()
    showcase._moc.cache_clear()
    return out


@app.post("/api/load/catalogue")
async def load_catalogue(file: UploadFile = File(...)):
    try:
        return loader.load_catalogue_csv(await file.read())
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/load/regions")
async def load_regions(file: UploadFile = File(...)):
    out = loader.load_regions_text(await file.read())
    overlay.invalidate()
    return out


@app.get("/api/sky/sources")
def sky_sources(n: int = 60_000):
    """A random sample of the catalogue for the background layer: flat [ra, dec, mag, ...]."""
    with db.conn() as c:
        total = c.execute("SELECT reltuples FROM pg_class WHERE oid = 'sc.sources'::regclass").fetchone()[0]
        frac = min(1.0, n / max(total, 1))
        rows = c.execute("SELECT ra, dec, mag FROM sc.sources WHERE random() < %s", (frac,)).fetchall()
    return {"total": int(total), "data": [round(v, 5) for r in rows for v in (r[0], r[1], r[2] or 0)]}


@app.get("/api/sky/cone")
def sky_cone(ra: float, dec: float, r: float, limit: int = 40_000):
    """Every source of a small field, for the zoomed-in view: itself a skycell cone search."""
    r = min(r, 6.0)
    with db.conn() as c:
        # A crowded field holds more than `limit` rows. A plain LIMIT would keep the first rows in
        # index (HEALPix) order, filling some cells and leaving others empty, so sample uniformly
        # instead, at the rate skycell's own estimate for the cone suggests.
        est = c.execute(
            "SELECT skycell_count_estimate('sc.sources', CIRCLE('ICRS', %s, %s, %s))", (ra, dec, r)
        ).fetchone()[0] or 0
        frac = min(1.0, limit / est) if est > 0 else 1.0
        rows = c.execute(
            "SELECT ra, dec, mag FROM sources "
            "WHERE 1 = CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', %s, %s, %s)) AND random() < %s LIMIT %s",
            (ra, dec, r, frac, int(limit * 1.3)),
        ).fetchall()
    return {"ra": ra, "dec": dec, "r": r, "fraction": frac,
            "data": [round(v, 6) for row in rows for v in (row[0], row[1], row[2] or 0)]}


@app.get("/api/sky/targets")
def sky_targets():
    with db.conn() as c:
        rows = c.execute("SELECT ra, dec FROM sc.targets").fetchall()
    return {"data": [round(v, 6) for r in rows for v in r]}


@app.get("/api/sky/regions")
def sky_regions():
    return overlay.all_regions()


@app.get("/api/engines")
def engines():
    return {**showcase.ENGINES, "legacy": "pgSphere + Q3C (ADQL translator)"}


@app.get("/api/showcases")
def showcases():
    return showcase.get_all()


@app.post("/api/query")
def query(body: QueryIn):
    return _run(body.engine, body.sql, body.key, body.repeats)


@app.post("/api/compare")
def compare(body: CompareIn):
    """Run one question on every engine that can express it."""
    return {eng: (_run(eng, sql, body.key, body.repeats) if sql else None) for eng, sql in body.sql.items()}


@app.post("/api/overlay")
def overlay_for(body: AdqlIn):
    return overlay.for_query(body.adql)


TOP_RE = re.compile(r"^\s*SELECT\s+(DISTINCT\s+)?TOP\s+(\d+)\s+", re.I)
COMMENT_RE = re.compile(r"^\s*--[^\n]*\n", re.M)


def _top_to_limit(sql: str) -> str:
    """ADQL's TOP n -> LIMIT n (the one non-geometry rewrite a demo needs)."""
    while COMMENT_RE.match(sql):  # leading comment lines
        sql = COMMENT_RE.sub("", sql, count=1)
    m = TOP_RE.match(sql)
    if not m:
        return sql
    return f"SELECT {m.group(1) or ''}" + sql[m.end():].rstrip().rstrip(";") + f" LIMIT {m.group(2)}"


@app.post("/api/translate")
def translate(body: AdqlIn):
    """ADQL -> skycell SQL and -> the pgSphere + Q3C SQL an archive runs today."""
    out = {}
    for engine, dialect in (("skycell", "skycell"), ("legacy", "pgsphere")):
        try:
            out[engine] = {"sql": _top_to_limit(adql_geometry.translate(body.adql, dialect))}
        except adql_geometry.TranslationError as e:
            out[engine] = {"error": str(e)}
    return out
