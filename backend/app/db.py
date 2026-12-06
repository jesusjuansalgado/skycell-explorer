"""Database access: one pool, three engines.

Every engine sees the same logical tables (`sources`, `targets`, `regions`) through its
own `search_path`:

* ``skycell``  -> schema ``sc``      (skycell cell index, ``skyregion`` footprints)
* ``pgsphere`` -> schema ``legacy``  (``spoint`` GiST, ``spoly`` hull + per-detector pieces)
* ``q3c``      -> schema ``legacy``  (``q3c_ang2ipix`` B-tree)
* ``legacy``   -> schema ``legacy``  (the pgSphere + Q3C pair the ADQL translator targets)
"""

from __future__ import annotations

import json
import os
import statistics
import time
from contextlib import contextmanager
from decimal import Decimal
from typing import Any

from psycopg_pool import ConnectionPool

# Connection: SKYEXPLORER_DSN, or the docker-compose database with its password taken from
# SKYEXPLORER_DB_PASSWORD (never stored in the repository).
DSN = os.environ.get("SKYEXPLORER_DSN") or "host=localhost port=55432 dbname=skyexplorer user=skycell"
DB_PASSWORD = os.environ.get("SKYEXPLORER_DB_PASSWORD")

SEARCH_PATHS = {
    "skycell": "sc, ext_skycell, public",
    "pgsphere": "legacy, ext_legacy, public",
    "q3c": "legacy, ext_legacy, public",
    "legacy": "legacy, ext_legacy, public",
}

# Rows shipped to the browser. Counting continues past these caps.
MAX_TABLE_ROWS = 500
MAX_POINTS = 25_000
MAX_KEYS = 250_000
STATEMENT_TIMEOUT_MS = 60_000
FAST_RUNS = 9            # timed runs for a fast query ...
FAST_BUDGET_MS = 200.0   # ... unless they add up to this first

pool = ConnectionPool(
    DSN, min_size=1, max_size=6, open=False,
    # Test a connection before handing it out, so a database restart costs a reconnect
    # instead of failing the next query on each pooled connection.
    check=ConnectionPool.check_connection,
    kwargs={"autocommit": True, **({"password": DB_PASSWORD} if DB_PASSWORD else {})},
)


def open_pool() -> None:
    pool.open(wait=True, timeout=30)


@contextmanager
def conn(engine: str = "skycell"):
    with pool.connection() as c:
        c.execute(f"SET search_path TO {SEARCH_PATHS[engine]}")
        yield c


def _jsonable(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (int, float, str, bool)) or v is None:
        return v
    return str(v)


def _plan_nodes(plan: dict) -> list[str]:
    """Flatten a JSON plan into readable node names, e.g. 'Custom Scan (SkycellCone)'."""
    out: list[str] = []

    def walk(p: dict) -> None:
        name = p.get("Node Type", "?")
        if name == "Custom Scan" and p.get("Custom Plan Provider"):
            name = f"Custom Scan ({p['Custom Plan Provider']})"
        rel = p.get("Index Name") or p.get("Relation Name")
        out.append(f"{name}{' on ' + rel if rel else ''}")
        for child in p.get("Plans", []):
            walk(child)

    walk(plan)
    return out


def run_query(engine: str, sql: str, repeats: int = 3, key: str | None = None) -> dict:
    """Run a read-only query: time it with EXPLAIN ANALYZE, then fetch its rows."""
    sql = sql.strip().rstrip(";")
    result: dict[str, Any] = {"engine": engine, "sql": sql}
    with conn(engine) as c:
        with c.transaction():
            c.execute("SET TRANSACTION READ ONLY")
            c.execute(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}")
            # Timing: the first run warms the cache, the median of the rest is reported.
            # repeats=1 (queries that take seconds) times a single run, with no warm-up.
            # Fast queries get more runs (up to FAST_RUNS within FAST_BUDGET_MS): sub-millisecond
            # timings jitter by tenths of a millisecond, so a median of three can mislead.
            exec_ms, plan_ms, plan_json = [], [], None
            warmup = 1 if repeats > 1 else 0
            i, spent = 0, 0.0
            while True:
                cur = c.execute(f"EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, FORMAT JSON) {sql}")
                doc = cur.fetchone()[0]
                doc = doc[0] if isinstance(doc, list) else json.loads(doc)[0]
                if i >= warmup:
                    exec_ms.append(doc["Execution Time"])
                    plan_ms.append(doc["Planning Time"])
                    spent += doc["Execution Time"] + doc["Planning Time"]
                plan_json = doc
                i += 1
                runs = len(exec_ms)
                if runs >= repeats and (repeats == 1 or runs >= FAST_RUNS or spent >= FAST_BUDGET_MS):
                    break
            # The text plan, without running the query again when it is slow.
            explain = "EXPLAIN (ANALYZE, TIMING OFF, COSTS OFF)" if warmup else "EXPLAIN (COSTS OFF)"
            text_plan = "\n".join(r[0] for r in c.execute(f"{explain} {sql}").fetchall())
            t0 = time.perf_counter()
            cur = c.execute(sql)
            cols = [d.name for d in cur.description]
            rows = cur.fetchall()
            wall_ms = (time.perf_counter() - t0) * 1000

    result.update(
        execution_ms=statistics.median(exec_ms),
        planning_ms=statistics.median(plan_ms),
        wall_ms=wall_ms,
        plan_text=text_plan,
        plan_nodes=_plan_nodes(plan_json["Plan"]),
        buffers_hit=plan_json["Plan"].get("Shared Hit Blocks", 0),
        buffers_read=plan_json["Plan"].get("Shared Read Blocks", 0),
        columns=cols,
        row_count=len(rows),
        rows=[[_jsonable(v) for v in r] for r in rows[:MAX_TABLE_ROWS]],
    )
    lower = [c.lower() for c in cols]
    # Positions to plot: the first ra/dec pair in the select list.
    if "ra" in lower and "dec" in lower:
        ira, idec = lower.index("ra"), lower.index("dec")
        result["points"] = [
            [float(r[ira]), float(r[idec])] for r in rows[:MAX_POINTS] if r[ira] is not None
        ]
    # A key for comparing engines row by row: ids of sources or of observations.
    key = key or next((k for k in ("id", "obs_id") if k in lower), None)
    if key and key in lower:
        ik = lower.index(key)
        result["key"] = key
        result["keys"] = [_jsonable(r[ik]) for r in rows[:MAX_KEYS]]
    return result


def scalar(sql: str, params: tuple = (), engine: str = "skycell") -> Any:
    with conn(engine) as c:
        row = c.execute(sql, params).fetchone()
        return row[0] if row else None


def fetchall(sql: str, params: tuple = (), engine: str = "skycell") -> list[tuple]:
    with conn(engine) as c:
        return c.execute(sql, params).fetchall()
