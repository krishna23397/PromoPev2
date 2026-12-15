"""The tables the tools read, loaded once per data version.

The data version is a hash of the file names, sizes and modification times, so a
regenerated folder or a new results.json is picked up on the next question and
an unchanged folder is never parsed twice.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import threading
from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import duckdb

from shelfguard.agreements import load_agreements
from shelfguard.csvdata import load_deductions, load_visits
from shelfguard.models import AgreementView, Deduction, Visit
from shelfguard.notes import (
    mechanic_shown,
    notes_cancel_display,
    notes_cancel_price,
    visit_out_of_stock,
)
from shelfguard.rules import _index_visits, _visits_by_store
from shelfguard.ruleset import DEFAULT, RuleSet, over
from shelfguard.scope import Scope
from shelfguard.standardize import DEFAULT_DATE_ORDER

# The only files a tool may read from a data folder. `_key/` is never on it.
ALLOWED_FILES = (
    "deductions.csv",
    "visits.csv",
    "sales_weekly.csv",
    "stores.csv",
    "retailers.csv",
    "products.csv",
    "field_executives.csv",
    "meta.json",
)


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def data_version(data_dir: Path, results_path: Path | None = None) -> str:
    parts: list[str] = []
    paths = [data_dir / name for name in ALLOWED_FILES]
    folder = data_dir / "agreements"
    if folder.is_dir():
        paths += sorted(folder.glob("*.md"))
    if results_path is not None:
        paths.append(results_path)
    for path in paths:
        if path.exists():
            stat = path.stat()
            parts.append(f"{path.name}:{stat.st_size}:{int(stat.st_mtime)}")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:10]


def _months(agreement: AgreementView) -> list[str]:
    months = []
    year, month = agreement.start.year, agreement.start.month
    while (year, month) <= (agreement.end.year, agreement.end.month):
        months.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return months


@dataclass
class StoreMonth:
    """One shop in one deal in one month, as the compliance rule sees it."""

    retailer_id: str
    agreement_id: str
    store_id: str
    month: str
    mechanic: str
    visits: int
    shown: int
    out_of_stock: int
    complied: bool


@dataclass
class Data:
    version: str
    data_dir: Path
    deductions: list[Deduction]
    visits: list[Visit]
    agreements: list[AgreementView]
    stores: dict[str, dict[str, str]]
    retailers: dict[str, str]
    products: dict[str, dict[str, str]]
    reps: dict[str, dict[str, str]]
    visit_reps: dict[str, str]
    # Sales are 750k rows: the chat keeps a per-shop summary; query_data reads the CSV.
    sales_units: dict[str, int]
    sales_stores: frozenset[str]
    results: dict[str, dict[str, Any]]
    meta: dict[str, Any]
    store_months: list[StoreMonth] = field(default_factory=list)
    agreement_text: dict[str, str] = field(default_factory=dict)
    date_order: str = DEFAULT_DATE_ORDER
    # The master filter this view covers ("all" for the whole data), and, when it is
    # narrower, the stores whose weekly sales the SQL tool may read.
    scope: str = "all"
    scope_text: str = ""
    scope_stores: frozenset[str] | None = None

    def id_widths(self) -> dict[str, int]:
        """Digits after the prefix, as this data writes its ids (S0001 -> 4)."""

        samples = {
            "deduction_id": [d.deduction_id for d in self.deductions[:1]],
            "agreement_id": [a.agreement_id for a in self.agreements[:1]],
            "store_id": list(self.stores)[:1],
            "retailer_id": list(self.retailers)[:1],
            "rep_id": list(self.reps)[:1],
        }
        return {
            kind: len(re.sub(r"^[A-Z]+", "", ids[0]))
            for kind, ids in samples.items()
            if ids
        }

    def retailer_name(self, retailer_id: str) -> str:
        return self.retailers.get(retailer_id, retailer_id)


def _sales_summary(path: Path) -> tuple[dict[str, int], frozenset[str]]:
    """Units per shop (negative or unreadable units left out) and every shop id seen, via DuckDB."""

    if not path.is_file():
        return {}, frozenset()
    with duckdb.connect(":memory:") as db:
        rows = db.execute(
            "SELECT store_id, SUM(CASE WHEN TRY_CAST(units AS DOUBLE) >= 0 "
            "THEN TRY_CAST(units AS DOUBLE) ELSE 0 END) "
            "FROM read_csv(?, header = true, all_varchar = true) GROUP BY store_id",
            [str(path)],
        ).fetchall()
    return (
        {str(store): int(units or 0) for store, units in rows},
        frozenset(str(store) for store, _ in rows),
    )


def _load(
    data_dir: Path,
    results_path: Path,
    version: str,
    ruleset: RuleSet,
    date_order: str = DEFAULT_DATE_ORDER,
) -> Data:
    stores_rows = _read_csv(data_dir / "stores.csv")
    folder = data_dir / "agreements"
    agreements = (
        load_agreements(folder, stores_rows, date_order) if folder.is_dir() else []
    )
    sales_units, sales_stores = _sales_summary(data_dir / "sales_weekly.csv")
    agreement_text = (
        {
            path.stem: path.read_text(encoding="utf-8")
            for path in sorted(folder.glob("*.md"))
        }
        if folder.is_dir()
        else {}
    )
    visits = (
        load_visits(data_dir / "visits.csv")
        if (data_dir / "visits.csv").exists()
        else []
    )
    visit_rows = _read_csv(data_dir / "visits.csv")
    results: dict[str, dict[str, Any]] = {}
    if results_path.exists():
        payload = json.loads(results_path.read_text(encoding="utf-8"))
        for row in payload.get("records", {}).get("deductions", []):
            results[row["deduction_id"]] = row
    meta_path = data_dir / "meta.json"
    data = Data(
        version=version,
        data_dir=data_dir,
        deductions=load_deductions(data_dir / "deductions.csv")
        if (data_dir / "deductions.csv").exists()
        else [],
        visits=visits,
        agreements=agreements,
        stores={row["store_id"]: row for row in stores_rows},
        retailers={
            row["retailer_id"]: row.get("name", "")
            for row in _read_csv(data_dir / "retailers.csv")
        },
        products={
            row["product_id"]: row for row in _read_csv(data_dir / "products.csv")
        },
        reps={
            row["rep_id"]: row for row in _read_csv(data_dir / "field_executives.csv")
        },
        visit_reps={
            row["visit_id"]: row.get("rep_id", "")
            for row in visit_rows
            if row.get("rep_id")
        },
        sales_units=sales_units,
        sales_stores=sales_stores,
        results=results,
        meta=json.loads(meta_path.read_text(encoding="utf-8"))
        if meta_path.exists()
        else {},
        agreement_text=agreement_text,
        date_order=date_order,
    )
    index = _index_visits(visits)
    for agreement in agreements:
        for month in _months(agreement):
            grouped = _visits_by_store(agreement, month, index)
            for store_id, rows in grouped.items():
                if not rows:
                    continue
                shown = sum(
                    1
                    for visit in rows
                    if mechanic_shown(
                        agreement.mechanic,
                        visit.display_present,
                        visit.shelf_share_pct,
                        visit.promo_price_seen,
                        agreement.shelf_share,
                        visit.rep_notes,
                        ruleset,
                    )
                )
                oos = sum(1 for visit in rows if visit_out_of_stock(visit, ruleset))
                data.store_months.append(
                    StoreMonth(
                        retailer_id=agreement.retailer_id,
                        agreement_id=agreement.agreement_id,
                        store_id=store_id,
                        month=month,
                        mechanic=agreement.mechanic,
                        visits=len(rows),
                        shown=shown,
                        out_of_stock=oos,
                        complied=over(shown, ruleset.mechanic_majority, len(rows))
                        and not over(oos, ruleset.out_of_stock_max, len(rows)),
                    )
                )
    return data


_CACHE: dict[tuple[str, str], Data] = {}
_LOCK = threading.Lock()


def load(
    data_dir: Path,
    results_path: Path,
    ruleset: RuleSet = DEFAULT,
    date_order: str = DEFAULT_DATE_ORDER,
) -> Data:
    version = data_version(data_dir, results_path)
    key = (str(data_dir.resolve()), f"{version}:{ruleset.version}:{date_order}")
    with _LOCK:
        cached = _CACHE.get(key)
        if cached is not None:
            return cached
        data = _load(data_dir, results_path, version, ruleset, date_order)
        _CACHE.clear()
        _CACHE[key] = data
        return data


_SCOPED: OrderedDict[tuple[str, str], Data] = OrderedDict()
_SCOPED_MAX = 16


def scoped(data: Data, scope: Scope) -> Data:
    """The same tables cut to the master filter's retailers and months.

    Every tool, the SQL tool included, then reads the slice only, so an answer costs
    what the slice holds. Kept per data version and scope (the last 16 slices).
    """

    if scope.everything:
        return data
    key = (data.version, scope.key())
    with _LOCK:
        hit = _SCOPED.get(key)
        if hit is not None:
            _SCOPED.move_to_end(key)
            return hit
    stores = {
        store_id: row
        for store_id, row in data.stores.items()
        if scope.has_retailer(row.get("retailer_id", ""))
    }
    deductions = [d for d in data.deductions if scope.contains(d.retailer_id, d.month)]
    agreements = [
        a
        for a in data.agreements
        if scope.has_retailer(a.retailer_id) and scope.overlaps(a.start, a.end)
    ]
    kept_agreements = {a.agreement_id for a in agreements}
    kept_lines = {d.deduction_id for d in deductions}
    view = replace(
        data,
        version=f"{data.version}~{hashlib.sha256(scope.key().encode()).hexdigest()[:8]}",
        deductions=deductions,
        visits=[
            v
            for v in data.visits
            if v.store_id in stores and scope.has_month(v.day.strftime("%Y-%m"))
        ],
        agreements=agreements,
        stores=stores,
        retailers={
            rid: name for rid, name in data.retailers.items() if scope.has_retailer(rid)
        },
        sales_units={s: u for s, u in data.sales_units.items() if s in stores},
        sales_stores=frozenset(s for s in data.sales_stores if s in stores),
        results={k: v for k, v in data.results.items() if k in kept_lines},
        store_months=[
            m for m in data.store_months if scope.contains(m.retailer_id, m.month)
        ],
        agreement_text={
            stem: text
            for stem, text in data.agreement_text.items()
            if stem.split("_amend_")[0] in kept_agreements
        },
        scope=scope.key(),
        scope_text=scope.describe(data.retailers),
        scope_stores=frozenset(stores),
    )
    with _LOCK:
        _SCOPED[key] = view
        while len(_SCOPED) > _SCOPED_MAX:
            _SCOPED.popitem(last=False)
    return view


def contradiction(visit: Visit, ruleset: RuleSet = DEFAULT) -> bool:
    """A ticked box the rep's own note takes back (display, price or stock)."""

    return (
        (
            visit.display_present is True
            and notes_cancel_display(visit.rep_notes, ruleset)
        )
        or (
            visit.promo_price_seen is True
            and notes_cancel_price(visit.rep_notes, ruleset)
        )
        or (not visit.out_of_stock and visit_out_of_stock(visit, ruleset))
    )


def by_key(rows: list[Any], key: str) -> dict[str, list[Any]]:
    grouped: dict[str, list[Any]] = defaultdict(list)
    for row in rows:
        grouped[getattr(row, key)].append(row)
    return grouped
