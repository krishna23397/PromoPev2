"""Data-quality checks for every file the use case reads.

Each issue names the file, the row or document, the kind of problem, how severe
it is, and what it would do in the real world if nobody noticed. Nothing is
dropped here. The gate (rules.yaml data_quality.gate) decides what happens:

  gate off (default)  every row is allowed; issues are listed as highlights
  gate on             a deduction built on a row or document with a held issue
                      goes to REVIEW DATA instead of being filed automatically

The checks work on rows and documents, so the pipeline block (from ctx.store)
and the desk (from a folder) run the same code.
"""

from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from shelfguard.agreements import parse_terms
from shelfguard.standardize import DEFAULT_DATE_ORDER

MECHANICS = {"display", "shelf_placement", "price_cut"}

# kind -> (severity, real-world impact). Severity "error" is held by default.
KINDS: dict[str, tuple[str, str]] = {
    "agreement_missing_fields": (
        "error",
        "The deal cannot be checked: a missing fee, date or threshold means a dispute could be filed against terms nobody signed.",
    ),
    "agreement_dates_reversed": (
        "error",
        "No month can fall inside the deal, so every deduction against it looks outside the dates.",
    ),
    "agreement_bad_date": (
        "error",
        "A date that cannot exist (30 February) is never guessed: the term it sets stays unread.",
    ),
    "agreement_bad_value": (
        "error",
        "A fee, threshold or mechanic outside the allowed values makes the compliance test meaningless.",
    ),
    "agreement_prose_conflict": (
        "error",
        "The signed text and the terms block disagree. The retailer can point at the prose and reject the dispute.",
    ),
    "agreement_promo_reused": (
        "error",
        "Two deals share one promo code, so a reference that names the code could belong to either.",
    ),
    "agreement_unknown_store": (
        "error",
        "The deal lists a shop that is not on the store master. Coverage is counted against a shop nobody can visit.",
    ),
    "agreement_store_other_retailer": (
        "error",
        "The deal lists a shop owned by another retailer. Visits there would be paid for twice.",
    ),
    "agreement_cluster_mismatch": (
        "warn",
        "The cluster and the store list name different shops. The store list is used; the cluster may be stale.",
    ),
    "agreement_unknown_product": (
        "warn",
        "The deal promotes a product that is not on the product master, so its sales cannot be joined.",
    ),
    "amendment_missing_fields": (
        "error",
        "The amendment does not say which deal it changes. It is applied by file name only.",
    ),
    "amendment_names_other_agreement": (
        "error",
        "The amendment text names a different deal than its file name, so the wrong terms may be changed.",
    ),
    "amendment_without_base": (
        "error",
        "An amendment exists for a deal that is not in the folder. Its terms are ignored.",
    ),
    "visit_unknown_store": (
        "error",
        "A visit was logged at a shop that does not exist. It may be a fabricated visit.",
    ),
    "visit_future_date": (
        "error",
        "A visit is dated after the data was taken. It cannot be real evidence.",
    ),
    "visit_bad_value": (
        "error",
        "Shelf share outside 0-100 or an unreadable checkbox: the visit cannot prove compliance either way.",
    ),
    "visit_duplicate_id": (
        "error",
        "Two visits share one id. One of them is a copy and would be counted twice.",
    ),
    "visit_notes_contradict": (
        "info",
        "The rep ticked the box and wrote the opposite in the notes. The note wins (statement rule).",
    ),
    "sales_unknown_store": (
        "warn",
        "Sales are booked to a shop that does not exist, so the sales lift for that deal is overstated.",
    ),
    "sales_unknown_product": (
        "warn",
        "Sales are booked to a product that does not exist.",
    ),
    "sales_bad_value": (
        "warn",
        "Negative units or a zero price make the sales lift wrong. Sales never decide a finding.",
    ),
    "deduction_unknown_store": (
        "warn",
        "The retailer cites a shop that is not on the store master.",
    ),
    "deduction_store_other_retailer": (
        "warn",
        "The retailer cites a shop owned by another retailer.",
    ),
}


@dataclass
class Issue:
    file: str
    kind: str
    detail: str
    line: int | None = None
    record_id: str = ""
    agreement_ids: list[str] = field(default_factory=list)
    store_id: str = ""
    month: str = ""

    @property
    def severity(self) -> str:
        return KINDS[self.kind][0]

    @property
    def impact(self) -> str:
        return KINDS[self.kind][1]

    def as_dict(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "line": self.line,
            "id": self.record_id,
            "kind": self.kind,
            "severity": self.severity,
            "detail": self.detail,
            "impact": self.impact,
            "agreement_ids": "|".join(self.agreement_ids),
            "store_id": self.store_id,
            "month": self.month,
            "route": "REVIEW DATA" if self.severity == "error" else "highlight",
        }


@dataclass
class Tables:
    """What the checks read. Rows are dicts of strings, as csv gives them."""

    stores: Sequence[Mapping[str, Any]] = ()
    products: Sequence[Mapping[str, Any]] = ()
    visits: Sequence[Mapping[str, Any]] = ()
    sales: Sequence[Mapping[str, Any]] = ()
    deductions: Sequence[Mapping[str, Any]] = ()
    documents: Sequence[Mapping[str, str]] = ()  # {"id": stem, "text": ...}
    as_of: date | None = None


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _date(value: Any) -> date | None:
    text = _text(value)
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _int(value: str) -> int | None:
    digits = re.sub(r"[^\d-]", "", value or "")
    try:
        return int(digits)
    except ValueError:
        return None


_PROSE_FEE = re.compile(r"monthly fee INR\s*([\d,]+)", re.IGNORECASE)
_PROSE_DATES = re.compile(r"from (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})")
_PROSE_THRESHOLD = re.compile(r"compliance threshold (\d+) percent", re.IGNORECASE)


def scan_tables(
    tables: Tables,
    *,
    required_agreement_fields: Sequence[str],
    required_amendment_fields: Sequence[str] = ("agreement_id",),
    disabled: Iterable[str] = (),
    date_order: str = DEFAULT_DATE_ORDER,
) -> list[Issue]:
    """Every issue in every table and document."""

    off = set(disabled)
    store_owner = {
        _text(row.get("store_id")): _text(row.get("retailer_id"))
        for row in tables.stores
        if _text(row.get("store_id"))
    }
    cluster_members: dict[str, set[str]] = defaultdict(set)
    for row in tables.stores:
        cluster_members[_text(row.get("cluster"))].add(_text(row.get("store_id")))
    products = {_text(row.get("product_id")) for row in tables.products}
    issues: list[Issue] = []
    issues += _agreement_issues(
        tables.documents,
        store_owner,
        cluster_members,
        products,
        list(required_agreement_fields),
        list(required_amendment_fields),
        date_order,
    )
    issues += _visit_issues(tables.visits, store_owner, tables.as_of)
    issues += _sales_issues(tables.sales, store_owner, products)
    issues += _deduction_issues(tables.deductions, store_owner)
    return [issue for issue in issues if issue.kind not in off]


def _agreement_issues(
    documents: Sequence[Mapping[str, str]],
    store_owner: Mapping[str, str],
    cluster_members: Mapping[str, set[str]],
    products: set[str],
    required: list[str],
    required_amendment: list[str],
    date_order: str = DEFAULT_DATE_ORDER,
) -> list[Issue]:
    issues: list[Issue] = []
    bases = {
        _text(doc["id"]).upper()
        for doc in documents
        if re.fullmatch(r"A\d{3}", _text(doc["id"]), re.IGNORECASE)
    }
    promo_owner: dict[str, str] = {}
    for doc in sorted(documents, key=lambda item: _text(item["id"])):
        stem = _text(doc["id"])
        name = f"agreements/{stem}.md"
        text = doc.get("text") or ""
        data, _quotes = parse_terms(text, date_order)
        amend = re.fullmatch(r"(A\d{3})_amend_(\d+)", stem, re.IGNORECASE)
        if amend:
            base_id = amend.group(1).upper()
            missing = [key for key in required_amendment if not data.get(key)]
            if missing:
                issues.append(
                    Issue(
                        name,
                        "amendment_missing_fields",
                        "Missing " + ", ".join(missing),
                        record_id=stem,
                        agreement_ids=[base_id],
                    )
                )
            named = _text(data.get("agreement_id")).upper()
            if named and named != base_id:
                issues.append(
                    Issue(
                        name,
                        "amendment_names_other_agreement",
                        f"File is for {base_id}; the text names {named}",
                        record_id=stem,
                        agreement_ids=[base_id],
                    )
                )
            if base_id not in bases:
                issues.append(
                    Issue(
                        name,
                        "amendment_without_base",
                        f"{base_id}.md is not in the folder",
                        record_id=stem,
                        agreement_ids=[base_id],
                    )
                )
            issues += _store_issues(name, stem, base_id, data, store_owner)
            continue
        if not re.fullmatch(r"A\d{3}", stem, re.IGNORECASE):
            continue
        agreement_id = stem.upper()
        refs = [agreement_id]
        # A whole cluster is a valid way to name the stores.
        missing = [
            key
            for key in required
            if not data.get(key) and not (key == "stores" and data.get("cluster"))
        ]
        if missing:
            issues.append(
                Issue(
                    name,
                    "agreement_missing_fields",
                    "Missing " + ", ".join(missing),
                    record_id=agreement_id,
                    agreement_ids=refs,
                )
            )
        start, end = _date(data.get("start_date")), _date(data.get("end_date"))
        if start and end and end < start:
            issues.append(
                Issue(
                    name,
                    "agreement_dates_reversed",
                    f"end_date {end} is before start_date {start}",
                    record_id=agreement_id,
                    agreement_ids=refs,
                )
            )
        bad: list[str] = []
        mechanic = _text(data.get("mechanic"))
        parts = [part for part in mechanic.split("+") if part]
        unknown = [part for part in parts if part not in MECHANICS]
        if unknown:
            bad.append(f"mechanic {'+'.join(unknown)!r}")
        fee = _int(data.get("monthly_fee_inr", ""))
        if data.get("monthly_fee_inr") and (fee is None or fee <= 0):
            bad.append(f"monthly_fee_inr {data.get('monthly_fee_inr')!r}")
        threshold = _int(data.get("compliance_threshold_pct", ""))
        if data.get("compliance_threshold_pct") and (
            threshold is None or not 0 <= threshold <= 100
        ):
            bad.append(f"compliance_threshold_pct {threshold}")
        if "shelf_placement" in parts and not data.get("shelf_share_pct"):
            bad.append("shelf_placement without shelf_share_pct")
        if bad:
            issues.append(
                Issue(
                    name,
                    "agreement_bad_value",
                    "; ".join(bad),
                    record_id=agreement_id,
                    agreement_ids=refs,
                )
            )
        if data.get("bad_dates"):
            issues.append(
                Issue(
                    name,
                    "agreement_bad_date",
                    "Dates that cannot exist: " + data["bad_dates"].replace("|", ", "),
                    record_id=agreement_id,
                    agreement_ids=refs,
                )
            )
        conflict = _prose_conflict(text, data)
        if conflict:
            issues.append(
                Issue(
                    name,
                    "agreement_prose_conflict",
                    conflict,
                    record_id=agreement_id,
                    agreement_ids=refs,
                )
            )
        promo = _text(data.get("promo_code")).upper()
        if promo:
            if promo in promo_owner and promo_owner[promo] != agreement_id:
                issues.append(
                    Issue(
                        name,
                        "agreement_promo_reused",
                        f"{promo} is also the code of {promo_owner[promo]}",
                        record_id=agreement_id,
                        agreement_ids=[agreement_id, promo_owner[promo]],
                    )
                )
            promo_owner.setdefault(promo, agreement_id)
        issues += _store_issues(name, agreement_id, agreement_id, data, store_owner)
        cluster = _text(data.get("cluster"))
        listed = {s.strip() for s in _text(data.get("stores")).split("|") if s.strip()}
        if cluster and listed and listed != cluster_members.get(cluster, listed):
            issues.append(
                Issue(
                    name,
                    "agreement_cluster_mismatch",
                    f"cluster {cluster} has {len(cluster_members[cluster])} shops; the list has {len(listed)}",
                    record_id=agreement_id,
                    agreement_ids=refs,
                )
            )
        unknown_products = [
            item.strip()
            for item in _text(data.get("products")).split("|")
            if item.strip() and products and item.strip() not in products
        ]
        if unknown_products:
            issues.append(
                Issue(
                    name,
                    "agreement_unknown_product",
                    "Not in products.csv: " + ", ".join(unknown_products),
                    record_id=agreement_id,
                    agreement_ids=refs,
                )
            )
    return issues


def _prose_conflict(text: str, data: Mapping[str, str]) -> str:
    """The sentence above the Terms block against the terms themselves."""

    prose = text.split("## Terms", 1)[0]
    problems: list[str] = []
    fee = _PROSE_FEE.search(prose)
    if fee and data.get("monthly_fee_inr"):
        said = int(fee.group(1).replace(",", ""))
        stated = _int(data["monthly_fee_inr"])
        if stated is not None and said != stated:
            problems.append(f"prose fee {said} vs terms {stated}")
    dates = _PROSE_DATES.search(prose)
    if dates:
        if data.get("start_date") and dates.group(1) != data["start_date"][:10]:
            problems.append(
                f"prose start {dates.group(1)} vs terms {data['start_date']}"
            )
        if data.get("end_date") and dates.group(2) != data["end_date"][:10]:
            problems.append(f"prose end {dates.group(2)} vs terms {data['end_date']}")
    threshold = _PROSE_THRESHOLD.search(prose)
    if threshold and data.get("compliance_threshold_pct"):
        stated = _int(data["compliance_threshold_pct"])
        if stated is not None and int(threshold.group(1)) != stated:
            problems.append(f"prose threshold {threshold.group(1)} vs terms {stated}")
    return "; ".join(problems)


def _store_issues(
    name: str,
    record_id: str,
    agreement_id: str,
    data: Mapping[str, str],
    store_owner: Mapping[str, str],
) -> list[Issue]:
    issues: list[Issue] = []
    retailer = _text(data.get("retailer_id"))
    for store_id in _text(data.get("stores")).split("|"):
        store_id = store_id.strip()
        if not store_id or not store_owner:
            continue
        if store_id not in store_owner:
            issues.append(
                Issue(
                    name,
                    "agreement_unknown_store",
                    f"{store_id} is not in stores.csv",
                    record_id=record_id,
                    agreement_ids=[agreement_id],
                    store_id=store_id,
                )
            )
        elif retailer and store_owner[store_id] != retailer:
            issues.append(
                Issue(
                    name,
                    "agreement_store_other_retailer",
                    f"{store_id} belongs to {store_owner[store_id]}, the deal is with {retailer}",
                    record_id=record_id,
                    agreement_ids=[agreement_id],
                    store_id=store_id,
                )
            )
    return issues


_BOOLS = {"", "true", "false"}


def _visit_issues(
    visits: Sequence[Mapping[str, Any]],
    store_owner: Mapping[str, str],
    as_of: date | None,
) -> list[Issue]:
    from shelfguard.notes import notes_cancel_display, notes_cancel_price

    issues: list[Issue] = []
    ids = Counter(_text(row.get("visit_id")) for row in visits)
    for line, row in enumerate(visits, start=2):
        visit_id = _text(row.get("visit_id"))
        store_id = _text(row.get("store_id"))
        day = _date(row.get("date"))
        month = day.strftime("%Y-%m") if day else ""

        def add(
            kind: str,
            detail: str,
            line: int = line,
            visit_id: str = visit_id,
            store_id: str = store_id,
            month: str = month,
        ) -> None:
            issues.append(
                Issue(
                    "visits.csv",
                    kind,
                    detail,
                    line=line,
                    record_id=visit_id,
                    store_id=store_id,
                    month=month,
                )
            )

        if store_owner and store_id not in store_owner:
            add("visit_unknown_store", f"{store_id} is not in stores.csv")
        if day is None:
            add("visit_bad_value", f"date {row.get('date')!r} is not a date")
        elif as_of and day > as_of:
            add("visit_future_date", f"{day} is after the data date {as_of}")
        if ids[visit_id] > 1:
            add("visit_duplicate_id", f"{visit_id} appears {ids[visit_id]} times")
        share = _text(row.get("shelf_share_pct"))
        if share:
            try:
                value = float(share)
            except ValueError:
                value = -1.0
            if not 0 <= value <= 100:
                add("visit_bad_value", f"shelf_share_pct {share}")
        for column in ("display_present", "promo_price_seen", "out_of_stock"):
            raw = _text(row.get(column)).lower()
            if raw not in _BOOLS and raw not in {"1", "0", "yes", "no"}:
                add("visit_bad_value", f"{column} {row.get(column)!r}")
        notes = _text(row.get("rep_notes"))
        display = _text(row.get("display_present")).lower() == "true"
        price = _text(row.get("promo_price_seen")).lower() == "true"
        if (display and notes_cancel_display(notes)) or (
            price and notes_cancel_price(notes)
        ):
            add("visit_notes_contradict", f"box ticked, note says {notes!r}")
    return issues


def _sales_issues(
    sales: Sequence[Mapping[str, Any]],
    store_owner: Mapping[str, str],
    products: set[str],
) -> list[Issue]:
    issues: list[Issue] = []
    for index, row in enumerate(sales, start=2):
        # Rows prefiltered by suspect_sales_sql carry their own file line.
        line = int(row.get("_line") or index)
        store_id = _text(row.get("store_id"))
        product_id = _text(row.get("product_id"))
        week = _text(row.get("week"))
        record = f"{week}/{store_id}/{product_id}"
        if store_owner and store_id not in store_owner:
            issues.append(
                Issue(
                    "sales_weekly.csv",
                    "sales_unknown_store",
                    f"{store_id} is not in stores.csv",
                    line=line,
                    record_id=record,
                    store_id=store_id,
                    month=week[:7],
                )
            )
        if products and product_id not in products:
            issues.append(
                Issue(
                    "sales_weekly.csv",
                    "sales_unknown_product",
                    f"{product_id} is not in products.csv",
                    line=line,
                    record_id=record,
                    store_id=store_id,
                    month=week[:7],
                )
            )
        units = _int(_text(row.get("units")))
        price = _int(_text(row.get("price")))
        if (units is not None and units < 0) or (price is not None and price <= 0):
            issues.append(
                Issue(
                    "sales_weekly.csv",
                    "sales_bad_value",
                    f"units {row.get('units')}, price {row.get('price')}",
                    line=line,
                    record_id=record,
                    store_id=store_id,
                    month=week[:7],
                )
            )
    return issues


def _deduction_issues(
    deductions: Sequence[Mapping[str, Any]], store_owner: Mapping[str, str]
) -> list[Issue]:
    issues: list[Issue] = []
    if not store_owner:
        return issues
    for line, row in enumerate(deductions, start=2):
        deduction_id = _text(row.get("deduction_id"))
        retailer = _text(row.get("retailer_id"))
        for store_id in _text(row.get("stores_cited")).split("|"):
            store_id = store_id.strip()
            if not store_id:
                continue
            if store_id not in store_owner:
                kind, detail = (
                    "deduction_unknown_store",
                    f"{store_id} is not in stores.csv",
                )
            elif store_owner[store_id] != retailer:
                kind, detail = (
                    "deduction_store_other_retailer",
                    f"{store_id} belongs to {store_owner[store_id]}",
                )
            else:
                continue
            issues.append(
                Issue(
                    "deductions.csv",
                    kind,
                    detail,
                    line=line,
                    record_id=deduction_id,
                    store_id=store_id,
                )
            )
    return issues


def held_deductions(
    issues: Sequence[Mapping[str, Any]],
    deductions: Sequence[Any],
    matches: Mapping[str, Sequence[str]],
    agreement_stores: Mapping[str, Iterable[str]],
    hold_severities: Iterable[str] = ("error",),
) -> dict[str, str]:
    """Which deductions rest on a row or document with a held issue.

    A deduction is held when one of its matched agreements has an issue, when a
    visit to one of that agreement's shops in the deduction's month has one, or
    when the deduction row itself has one.
    """

    severities = set(hold_severities)
    by_agreement: dict[str, list[str]] = defaultdict(list)
    by_store_month: dict[tuple[str, str], list[str]] = defaultdict(list)
    by_deduction: dict[str, list[str]] = defaultdict(list)
    for issue in issues:
        if issue["severity"] not in severities:
            continue
        label = f"{issue['kind']} in {issue['file']}" + (
            f" line {issue['line']}" if issue.get("line") else ""
        )
        for agreement_id in _text(issue.get("agreement_ids")).split("|"):
            if agreement_id:
                by_agreement[agreement_id].append(label)
        if issue["file"] == "visits.csv" and issue.get("store_id"):
            by_store_month[(issue["store_id"], issue.get("month") or "")].append(label)
        if issue["file"] == "deductions.csv":
            by_deduction[_text(issue.get("id"))].append(label)
    held: dict[str, str] = {}
    for deduction in deductions:
        reasons: list[str] = list(by_deduction.get(deduction.deduction_id, []))
        for agreement_id in matches.get(deduction.deduction_id, []):
            reasons += by_agreement.get(agreement_id, [])
            for store_id in agreement_stores.get(agreement_id, ()):
                reasons += by_store_month.get((store_id, deduction.month), [])
        if reasons:
            unique = list(dict.fromkeys(reasons))
            held[deduction.deduction_id] = "; ".join(unique[:3]) + (
                f" (+{len(unique) - 3} more)" if len(unique) > 3 else ""
            )
    return held


# ---------- folder wrappers for the desk and the chat ----------


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def suspect_sales_sql(sales: str, stores: str, products: str) -> str:
    """Only the sales rows a check could flag, with their line in the file.

    Sales run to hundreds of thousands of rows; DuckDB filters them so Python
    checks a handful. `rowid` is the load order, so `rowid + 2` is the CSV line.
    """

    return (
        f"SELECT rowid + 2 AS _line, week, store_id, product_id, units, price FROM {sales} "
        f"WHERE store_id NOT IN (SELECT store_id FROM {stores}) "
        f"OR product_id NOT IN (SELECT product_id FROM {products}) "
        "OR TRY_CAST(units AS DOUBLE) < 0 OR TRY_CAST(price AS DOUBLE) <= 0 "
        "ORDER BY rowid"
    )


def _suspect_sales(data_dir: Path) -> list[dict[str, Any]]:
    import duckdb

    sales = data_dir / "sales_weekly.csv"
    if not sales.is_file():
        return []
    with duckdb.connect(":memory:") as db:
        for name in ("sales_weekly", "stores", "products"):
            path = data_dir / f"{name}.csv"
            if path.is_file():
                db.execute(
                    f"CREATE TABLE {name} AS SELECT * FROM "
                    "read_csv(?, header = true, all_varchar = true)",
                    [str(path)],
                )
            else:  # no master file: nothing counts as unknown
                db.execute(f"CREATE TABLE {name} AS SELECT * FROM sales_weekly LIMIT 0")
        if not (data_dir / "stores.csv").is_file():
            db.execute("INSERT INTO stores SELECT * FROM sales_weekly")
        if not (data_dir / "products.csv").is_file():
            db.execute("INSERT INTO products SELECT * FROM sales_weekly")
        cursor = db.execute(suspect_sales_sql("sales_weekly", "stores", "products"))
        columns = [column[0] for column in cursor.description or []]
        return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def tables_from_folder(data_dir: Path) -> Tables:
    import json

    folder = data_dir / "agreements"
    documents = (
        [
            {"id": path.stem, "text": path.read_text(encoding="utf-8")}
            for path in sorted(folder.glob("*.md"))
        ]
        if folder.is_dir()
        else []
    )
    as_of = None
    meta = data_dir / "meta.json"
    if meta.exists():
        as_of = _date(json.loads(meta.read_text(encoding="utf-8")).get("as_of_date"))
    return Tables(
        stores=_read_csv(data_dir / "stores.csv"),
        products=_read_csv(data_dir / "products.csv"),
        visits=_read_csv(data_dir / "visits.csv"),
        sales=_suspect_sales(data_dir),
        deductions=_read_csv(data_dir / "deductions.csv"),
        documents=documents,
        as_of=as_of,
    )


def scan(data_dir: Path, root: Path | None = None) -> list[dict[str, Any]]:
    """Every issue in a data folder, using the checks named in rules.yaml."""

    from shelfguard.rules_config import load_rules

    rules = load_rules(root)
    quality = rules["data_quality"]
    issues = scan_tables(
        tables_from_folder(data_dir),
        required_agreement_fields=quality["required_agreement_fields"],
        required_amendment_fields=quality["required_amendment_fields"],
        disabled=quality["disabled_checks"],
        date_order=rules["standardize"]["date_order"],
    )
    return [issue.as_dict() for issue in issues]


def summarise(issues: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One row per file and kind, worst first."""

    order = {"error": 0, "warn": 1, "info": 2}
    counts: Counter[tuple[str, str, str]] = Counter(
        (row["file"].split("/")[0], row["kind"], row["severity"]) for row in issues
    )
    rows = [
        {
            "file": file,
            "kind": kind,
            "severity": severity,
            "count": count,
            "impact": KINDS[kind][1],
        }
        for (file, kind, severity), count in counts.items()
    ]
    rows.sort(key=lambda row: (order[row["severity"]], -row["count"]))
    return rows


def review_data(data_dir: Path, root: Path | None = None) -> dict[str, Any]:
    from shelfguard.rules_config import load_rules

    quality = load_rules(root)["data_quality"]
    issues = scan(data_dir, root)
    gate = bool(quality["gate"])
    held = [row for row in issues if row["severity"] in quality["hold_severities"]]
    return {
        "gate": "on" if gate else "off",
        "route": "REVIEW DATA" if gate else "allowed",
        "issues": issues,
        "summary": summarise(issues),
        "count": len(issues),
        "held_kinds": len(held),
        "note": (
            f"The gate is on. Deductions resting on the {len(held)} held issues go to REVIEW DATA and are not filed."
            if gate
            else "The gate is off, so every row is allowed. The issues are listed for a person to see."
        ),
    }
