"""A read-only SQL view of the data, for questions no ready-made tool answers.

The model writes one SELECT over the tables below; the result comes back as rows
it must quote. The engine is DuckDB, in memory: the big sales file is read
straight from CSV into columns (0.2 s for 750k rows); the small tables come from
the already-parsed data, so `agreements` holds the standardized terms after
amendments, not the raw text.

Guard rails, enforced by DuckDB itself rather than by reading the text:

- exactly one statement, and it must parse as a SELECT (no DDL, DML, COPY,
  ATTACH, SET, PRAGMA, INSTALL or LOAD);
- external access is switched off and the configuration locked once the tables
  are loaded, so a query cannot read or write files (`_key/` included), attach a
  database, reach the network or switch the lock off again;
- at most MAX_ROWS rows come back, a timer interrupts a query after
  TIMEOUT_SECONDS, and memory and threads are capped.

Built once per data version, shared by every question on it.
"""

from __future__ import annotations

import threading
from typing import Any

import duckdb

from shelfguard.assistant.data import Data

MAX_ROWS = 200
TIMEOUT_SECONDS = 5.0
MEMORY_LIMIT = "512MB"
_CHUNK = 500

# Table -> (column: meaning). The model sees this as the tool's schema.
SCHEMA: dict[str, dict[str, str]] = {
    "stores": {"store_id": "", "retailer_id": "", "region": "", "cluster": ""},
    "retailers": {"retailer_id": "", "name": ""},
    "products": {"product_id": "", "brand": "", "category": "", "list_price": "INR"},
    "field_executives": {"rep_id": "", "name": "", "region": ""},
    "agreements": {
        "agreement_id": "terms after amendments",
        "retailer_id": "",
        "promo_code": "",
        "mechanic": "display|price_cut|shelf_placement, '+' joins several",
        "start_date": "",
        "end_date": "",
        "monthly_fee_inr": "",
        "threshold_pct": "",
        "cluster": "",
    },
    "agreement_stores": {"agreement_id": "", "store_id": "a shop the deal covers"},
    "agreement_products": {"agreement_id": "", "product_id": ""},
    "deductions": {
        "deduction_id": "",
        "retailer_id": "",
        "invoice_id": "",
        "date": "",
        "month": "YYYY-MM",
        "amount": "INR taken",
        "stores_cited": "pipe list",
        "reference_text": "",
    },
    "deduction_stores": {"deduction_id": "", "store_id": "a shop the line cites"},
    "findings": {
        "deduction_id": "",
        "agreement_ids": "pipe list",
        "finding": "valid|invalid|partial|no_agreement|insufficient_evidence",
        "reason": "",
        "disputable_amount": "INR",
        "route": "auto_filed|analyst|review_data|none",
    },
    "visits": {
        "visit_id": "",
        "store_id": "",
        "date": "",
        "month": "YYYY-MM",
        "rep_id": "empty when the data has none",
        "display_present": "1|0|null",
        "shelf_share_pct": "",
        "promo_price_seen": "1|0|null",
        "out_of_stock": "1|0|null",
        "rep_notes": "",
    },
    "store_months": {
        "agreement_id": "",
        "store_id": "",
        "month": "",
        "mechanic": "",
        "visits": "",
        "shown": "visits that showed the mechanic (notes applied)",
        "out_of_stock": "box ticked or note reports it",
        "complied": "1|0",
    },
    "sales_weekly": {
        "week": "Monday",
        "store_id": "",
        "product_id": "",
        "units": "",
        "price": "INR",
    },
}

_TYPES = {
    "list_price": "DOUBLE",
    "monthly_fee_inr": "BIGINT",
    "threshold_pct": "INTEGER",
    "amount": "BIGINT",
    "disputable_amount": "BIGINT",
    "shelf_share_pct": "DOUBLE",
    "display_present": "INTEGER",
    "promo_price_seen": "INTEGER",
    "out_of_stock": "INTEGER",
    "visits": "INTEGER",
    "shown": "INTEGER",
    "complied": "INTEGER",
}


def schema_text(data: Data | None = None) -> str:
    """The tables as the model sees them. Data with no field executives shows no rep columns,
    so the model cannot mistake an empty column for a source."""

    no_reps = data is not None and not data.visit_reps
    parts = []
    for table, cols in SCHEMA.items():
        if no_reps and table == "field_executives":
            continue
        names = [name for name in cols if not (no_reps and name == "rep_id")]
        parts.append(f"{table}({', '.join(names)})")
    return "; ".join(parts)


def _num(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _bool(value: Any) -> int | None:
    return None if value is None else int(bool(value))


def _rows(data: Data) -> dict[str, list[tuple[Any, ...]]]:
    """The small tables, from the already-parsed data."""

    return {
        "stores": [
            (s["store_id"], s.get("retailer_id"), s.get("region"), s.get("cluster"))
            for s in data.stores.values()
        ],
        "retailers": list(data.retailers.items()),
        "products": [
            (
                p["product_id"],
                p.get("brand"),
                p.get("category"),
                _num(p.get("list_price")),
            )
            for p in data.products.values()
        ],
        "field_executives": [
            (r["rep_id"], r.get("name"), r.get("region")) for r in data.reps.values()
        ],
        "agreements": [
            (
                a.agreement_id,
                a.retailer_id,
                a.promo_code,
                a.mechanic,
                a.start.isoformat(),
                a.end.isoformat(),
                a.fee,
                a.threshold_pct,
                a.cluster,
            )
            for a in data.agreements
        ],
        "agreement_stores": [
            (a.agreement_id, s) for a in data.agreements for s in sorted(a.stores)
        ],
        "agreement_products": [
            (a.agreement_id, p) for a in data.agreements for p in a.products
        ],
        "deductions": [
            (
                d.deduction_id,
                d.retailer_id,
                d.invoice_id,
                d.day.isoformat(),
                d.day.isoformat()[:7],
                d.amount,
                "|".join(d.stores_cited),
                d.reference_text,
            )
            for d in data.deductions
        ],
        "deduction_stores": [
            (d.deduction_id, s) for d in data.deductions for s in d.stores_cited
        ],
        "findings": [
            (
                r["deduction_id"],
                "|".join(r.get("agreement_ids") or []),
                r.get("finding"),
                r.get("reason"),
                r.get("disputable_amount"),
                r.get("route"),
            )
            for r in data.results.values()
        ],
        "visits": [
            (
                v.visit_id,
                v.store_id,
                v.day.isoformat() if v.day else None,
                v.day.isoformat()[:7] if v.day else None,
                data.visit_reps.get(v.visit_id),
                _bool(v.display_present),
                v.shelf_share_pct,
                _bool(v.promo_price_seen),
                _bool(v.out_of_stock),
                v.rep_notes,
            )
            for v in data.visits
        ],
        "store_months": [
            (
                m.agreement_id,
                m.store_id,
                m.month,
                m.mechanic,
                m.visits,
                m.shown,
                m.out_of_stock,
                int(m.complied),
            )
            for m in data.store_months
        ],
    }


def _build(data: Data) -> duckdb.DuckDBPyConnection:
    db = duckdb.connect(":memory:")
    db.execute(f"SET memory_limit = '{MEMORY_LIMIT}'")
    db.execute("SET threads = 2")
    for table, rows in _rows(data).items():
        columns = ", ".join(
            f"{name} {_TYPES.get(name, 'VARCHAR')}" for name in SCHEMA[table]
        )
        db.execute(f"CREATE TABLE {table} ({columns})")
        # Many rows per statement: DuckDB's executemany pays per row.
        marks = "(" + ", ".join("?" for _ in SCHEMA[table]) + ")"
        for start in range(0, len(rows), _CHUNK):
            chunk = rows[start : start + _CHUNK]
            db.execute(
                f"INSERT INTO {table} VALUES {', '.join(marks for _ in chunk)}",
                [value for row in chunk for value in row],
            )
    sales = data.data_dir / "sales_weekly.csv"
    if sales.is_file():
        # Typed leniently: a bad cell becomes NULL instead of failing the load.
        # Under a master filter only the filter's stores are read.
        where = ""
        if data.scope_stores is not None:
            db.execute("CREATE TEMP TABLE scope_stores (store_id VARCHAR)")
            db.executemany(
                "INSERT INTO scope_stores VALUES (?)",
                [(store,) for store in sorted(data.scope_stores)],
            )
            where = " WHERE store_id IN (SELECT store_id FROM scope_stores)"
        db.execute(
            "CREATE TABLE sales_weekly AS SELECT week, store_id, product_id, "
            "TRY_CAST(units AS DOUBLE) AS units, TRY_CAST(price AS DOUBLE) AS price "
            "FROM read_csv(?, header = true, all_varchar = true)" + where,
            [str(sales)],
        )
    else:
        db.execute(
            "CREATE TABLE sales_weekly (week VARCHAR, store_id VARCHAR, "
            "product_id VARCHAR, units DOUBLE, price DOUBLE)"
        )
    # From here on nothing can touch a file, the network or these settings.
    db.execute("SET enable_external_access = false")
    db.execute("SET lock_configuration = true")
    return db


_DBS: dict[str, duckdb.DuckDBPyConnection] = {}
_LOCK = threading.Lock()


class QueryRefused(ValueError):
    """The query is not a single bounded read of the allowed tables."""


def _connection(data: Data) -> duckdb.DuckDBPyConnection:
    with _LOCK:
        db = _DBS.get(data.version)
        if db is None:
            for old in _DBS.values():
                old.close()
            _DBS.clear()
            db = _DBS[data.version] = _build(data)
        return db


def run_query(data: Data, sql: str) -> tuple[list[str], list[tuple[Any, ...]], bool]:
    """Run one read-only SELECT. Returns columns, rows (at most MAX_ROWS) and whether more were cut."""

    text = sql.strip().rstrip(";").strip()
    if not text:
        raise QueryRefused("empty query")
    if "_key" in text.lower():
        raise QueryRefused("the answer key is never read")
    try:
        statements = duckdb.extract_statements(text)
    except duckdb.Error as exc:
        raise QueryRefused(f"not valid SQL: {str(exc).splitlines()[0]}") from exc
    if len(statements) != 1:
        raise QueryRefused("one statement only")
    if statements[0].type != duckdb.StatementType.SELECT:
        raise QueryRefused(f"only SELECT is allowed, not {statements[0].type.name}")
    cursor = _connection(data).cursor()  # its own handle, safe across threads
    timer = threading.Timer(TIMEOUT_SECONDS, cursor.interrupt)
    timer.start()
    try:
        cursor.execute(text)
        columns = [column[0] for column in cursor.description or []]
        rows = cursor.fetchmany(MAX_ROWS + 1)
    except duckdb.InterruptException as exc:
        raise QueryRefused(
            f"the query ran past {TIMEOUT_SECONDS:.0f} s; narrow it"
        ) from exc
    except duckdb.PermissionException as exc:
        raise QueryRefused("files, databases and the network are off limits") from exc
    except duckdb.Error as exc:
        raise QueryRefused(str(exc).splitlines()[0]) from exc
    finally:
        timer.cancel()
        cursor.close()
    return columns, rows[:MAX_ROWS], len(rows) > MAX_ROWS
