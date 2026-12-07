# skycell explorer

A visual, live comparison of [skycell](https://github.com/jesusjuansalgado/skycell) with
pgSphere and Q3C. One PostgreSQL 18 holds the same catalogue and footprints three ways.
Every query runs on all three engines, and the app shows each engine's timing, plan and
row-by-row agreement. The sky shows:

- the catalogue;
- the region the query asked for, drawn exactly as skycell's MOC cells, holes and gaps included;
- what each engine returned. Rows another engine gets wrong are red (extra) or amber (missed).

![A survey field less three bright-star masks: the query region on the sky, the three engines' timings and plans, and the matching rows](docs/images/masked-field.jpg)

*A 0.6° survey field less three bright-star masks: one STC-S region for skycell. All three
engines return the same 4,311 rows; pgSphere and Q3C need one predicate per mask.*

```
db/        Postgres 18 + skycell v0.60 (built from source) + pgSphere 1.5 + Q3C 2.0
backend/   FastAPI (uv): loaders, query runner, showcase queries, ADQL translation
frontend/  React + Vite: canvas sky (d3-geo, globe / Mollweide), CodeMirror SQL, comparison panels
```

## Run

Pick a password for the local database and export it in every shell you use (compose
and the backend both read it; it is never stored in the repository):

```bash
export SKYEXPLORER_DB_PASSWORD=choose-one
docker compose up -d --build          # first build compiles skycell (~2 min); listens on 127.0.0.1:55432
cd backend && uv sync && uv run uvicorn app.main:app --port 8000
cd frontend && npm install && npm run dev   # http://localhost:5173
```

`SKYEXPLORER_DSN` points the backend at another database instead: it needs the three
extensions installed as `db/init.sql` does.

On first start the app opens **Load data**: generate a synthetic sky (1M sources and
2,000 footprints take about 15 s), or upload your own files:

- **Catalogue:** a CSV with `ra`, `dec` (also `raj2000/dej2000`), and optionally `id`/`source_id` and `mag`.
- **Footprints:** STC-S, one per line, as `STC-S`, `obs_id | STC-S` or `obs_id | kind | STC-S`.
  Any form skycell reads is accepted: CIRCLE, BOX, POLYGON, UNION, INTERSECTION, DIFFERENCE, NOT, MOC.

## How the data is stored

| | skycell (`sc.*`) | pgSphere / Q3C (`legacy.*`) |
|---|---|---|
| sources, targets | heap in cell order, B-tree on `skycell_ang2cell(ra, dec)` | heap in Q3C order, B-tree on `q3c_ang2ipix` + GiST on `spoint` |
| footprints | `regions.s_region skyregion` (exact composites), GiST | `regions.s_region spoly`: the convex hull an ObsCore table keeps; `region_pieces`: one row per detector / mask, where the shape allows it |

## Showcase queries

They are grouped by theme:

- **Baseline:** cone, 1″ cross-match, 50 nearest.
- **Polygons:** convex, non-convex.
- **Composite search regions:** annulus, field less star masks, five ORed circles (skycell folds them into one region), MOC.
- **Stored footprints:** which observations saw a source under a coronagraph mask, a field in a CCD gap, a circle across two mosaic beams, sources on an eight-detector camera, true exposed area.
- **Statistics:** `skycell_count_estimate`, and the exact count it approximates.

![pgSphere's convex hull of an eight-detector footprint returns the sources in the gaps between detectors, drawn in red](docs/images/detector-gaps.jpg)

*Sources on an eight-detector, NIRCam-like footprint, showing pgSphere's answer. Its convex
hull returns 131 sources that fall between the detectors (red). Per-detector rows get
skycell's 545, at a cost; Q3C cannot read a stored footprint.*

![The 1-arcsecond cross-match written with DISTANCE: skycell uses its index, pgSphere and Q3C compare every pair](docs/images/distance-xmatch.jpg)

*The 1″ cross-match written as `DISTANCE(...) < r`. skycell plans it as a cone per target;
pgSphere and Q3C compare every target with every source, a few hundred times slower here.*

![An order-10 MOC used as the search region, its cells drawn on the sky](docs/images/moc.jpg)

*A MOC as the search region. Its cells are ranges of skycell's own index; pgSphere's `smoc`
gets the same rows from a sequential scan, and Q3C has no MOC type.*

Timings in the images come from one laptop and vary from run to run.

Each one says what pgSphere or Q3C must give up to answer it. The queries are in
`backend/app/showcase.py`, and a new entry appears in the UI as it is. **Free ADQL** runs
your own query through skycell's reference translator (vendored from the repo, MIT), for
skycell and for the pgSphere + Q3C pair.

Timings are the median `EXPLAIN ANALYZE` (planning + execution) of warm runs on your
machine: at least three, up to nine for sub-millisecond queries, and a single run for
showcases that take seconds. They show the trend, not benchmark-grade numbers: see skycell's `bench/` for those.
Queries run in read-only transactions with a 60 s timeout. This is a local demo with
demo credentials: don't expose it.

## Licence

MIT, as skycell itself; see [LICENSE](LICENSE). `backend/app/adql_geometry.py` is vendored
from skycell's `adql_geometry/python` under the same licence.
