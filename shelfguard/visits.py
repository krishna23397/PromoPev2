"""Store visits, checked against the till: what the rep reported, and whether sales agree.

The finding rules decide compliance from the visits alone (the statement's rule).
This module adds a second look for people, and never changes a finding:

- the data-quality issues already found in visits.csv (unknown shop, duplicate id,
  future date, unreadable value, a note that contradicts the box);
- out of stock: a visit marked out of stock while every product of the deal sold
  normally that month; and a deal product with no sales in a week (a possible
  stock-out the visits may have missed). Sales are per product, visits are per shop;
- price cuts: the sale price in sales_weekly.csv against the list price in
  products.csv, per shop, product and week. The agreements state no promo price or
  discount, so "below the list price" is the test. A visit that saw the promo price
  while the till sold at full price, or a visit that saw full price while the till
  sold at a discount, is shown with the sales lines as evidence.

Every sales citation uses the table's key columns: week|store_id|product_id.
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from shelfguard.agreements import load_agreements
from shelfguard.models import AgreementView
from shelfguard.notes import notes_cancel_price
from shelfguard.quality import scan
from shelfguard.scope import EVERYTHING, Scope, month_of

# A month sells "normally" when its units per week reach this share of the
# weekly average in the 8 weeks before the deal.
NORMAL_SHARE = 0.8

CHECKS: dict[str, dict[str, str]] = {
    "visit_notes_contradict": {
        "label": "Note against the box",
        "severity": "info",
        "explain": "The rep ticked the box and wrote the opposite in the note. The note wins.",
    },
    "oos_but_selling": {
        "label": "Out of stock, yet sold",
        "severity": "warn",
        "explain": "The visit says out of stock, yet every product of the deal sold normally that month.",
    },
    "price_seen_full_price": {
        "label": "Promo seen, till full",
        "severity": "warn",
        "explain": "The visit saw the promo price, but the till sold a deal product at or above its list price that month.",
    },
    "price_missed_discounted": {
        "label": "Full price, till cheaper",
        "severity": "warn",
        "explain": "The visit says the promo price was not on the shelf, but the till sold every deal product below its list price that month.",
    },
    "visit_unknown_store": {
        "label": "Shop not in stores.csv",
        "severity": "error",
        "explain": "No such shop: the visit counts for no deal.",
    },
    "visit_duplicate_id": {
        "label": "Same visit id twice",
        "severity": "error",
        "explain": "Two visits share an id, so one may be counted twice.",
    },
    "visit_future_date": {
        "label": "Visit in the future",
        "severity": "error",
        "explain": "The visit is dated after the data's as-of date.",
    },
    "visit_bad_value": {
        "label": "Unreadable value",
        "severity": "error",
        "explain": "A box or the shelf share can't be read.",
    },
}


def _rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _deal_sales(
    path: Path, stores: set[str], products: set[str]
) -> list[dict[str, str]]:
    """Only the sales of deal shops and deal products, filtered in DuckDB (not 750k Python rows)."""

    if not path.exists() or not stores:
        return []
    import duckdb

    with duckdb.connect(":memory:") as db:
        cursor = db.execute(
            "SELECT week, store_id, product_id, units, price "
            "FROM read_csv(?, header = true, all_varchar = true) "
            "WHERE store_id IN (SELECT unnest(?::VARCHAR[])) "
            "AND (len(?::VARCHAR[]) = 0 OR product_id IN (SELECT unnest(?::VARCHAR[])))",
            [str(path), sorted(stores), sorted(products), sorted(products)],
        )
        columns = [column[0] for column in cursor.description or []]
        return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def _int(value: str | None) -> int | None:
    try:
        return int(float(str(value)))
    except (TypeError, ValueError):
        return None


def _true(value: str | None) -> bool:
    return str(value or "").strip().lower() == "true"


class _Sales:
    """Weekly sales per shop and product, with the pre-deal baseline."""

    def __init__(self, rows: list[dict[str, str]]) -> None:
        self.by_key: dict[tuple[str, str], dict[str, tuple[int, int]]] = defaultdict(
            dict
        )
        for row in rows:
            units, price = _int(row.get("units")), _int(row.get("price"))
            if units is None or price is None:
                continue
            self.by_key[(row["store_id"], row["product_id"])][row["week"]] = (
                units,
                price,
            )

    def month(self, store: str, product: str, month: str) -> list[tuple[str, int, int]]:
        weeks = self.by_key.get((store, product), {})
        return sorted(
            (week, u, p) for week, (u, p) in weeks.items() if week[:7] == month
        )

    def baseline(self, store: str, product: str, start: date) -> float | None:
        before = [
            u
            for week, (u, _p) in self.by_key.get((store, product), {}).items()
            if week < start.isoformat()
        ]
        return sum(before) / len(before) if before else None

    def deal_weeks(
        self, store: str, product: str, deal: AgreementView
    ) -> dict[str, tuple[int, int]]:
        start, end = deal.start.isoformat(), deal.end.isoformat()
        return {
            w: v
            for w, v in self.by_key.get((store, product), {}).items()
            if start <= w <= end
        }


def _cite(
    week: str, store: str, product: str, units: int, price: int, list_price: int | None
) -> dict[str, Any]:
    vs = "" if list_price is None else f" (list {list_price})"
    return {
        "source": "sales_weekly",
        "id": f"{week}|{store}|{product}",
        "quote": f"{units} units at {price}{vs}",
    }


def review_visits(
    data_dir: Path,
    root: Path | None = None,
    results_path: Path | None = None,
    scope: Scope = EVERYTHING,
) -> dict[str, Any]:
    """Every visit with a problem, the evidence for it, and the totals. Changes nothing.

    Under a master filter, only the visits to its retailers' stores in its months, and
    the deals of those retailers that run in those months, are read."""

    stores = _rows(data_dir / "stores.csv")
    known = {row["store_id"] for row in stores}
    agreements = load_agreements(data_dir / "agreements", stores)
    visits = _rows(data_dir / "visits.csv")
    if not scope.everything:
        in_scope = {
            row["store_id"]
            for row in stores
            if scope.has_retailer(row.get("retailer_id", ""))
        }
        visits = [
            v
            for v in visits
            if v.get("store_id") in in_scope
            and scope.has_month(month_of(v.get("date")))
        ]
        agreements = [
            a
            for a in agreements
            if scope.has_retailer(a.retailer_id) and scope.overlaps(a.start, a.end)
        ]
    sales = _Sales(
        _deal_sales(
            data_dir / "sales_weekly.csv",
            {store for deal in agreements for store in deal.stores},
            {product for deal in agreements for product in deal.products},
        )
    )
    list_price = {
        row["product_id"]: _int(row.get("list_price"))
        for row in _rows(data_dir / "products.csv")
    }

    deals_at: dict[str, list[AgreementView]] = defaultdict(list)
    for deal in agreements:
        for store in deal.stores:
            deals_at[store].append(deal)

    def deal_for(store: str, day: str) -> AgreementView | None:
        for deal in deals_at.get(store, []):
            if deal.start.isoformat() <= day <= deal.end.isoformat():
                return deal
        return None

    # Which deductions rest on a deal and month: from the last run, if there is one.
    rests_on: dict[tuple[str, str], list[str]] = defaultdict(list)
    months = {
        row["deduction_id"]: str(row.get("period_start", ""))[:7]
        for row in _rows(data_dir / "deductions.csv")
    }
    if results_path is not None and results_path.exists():
        try:
            records = json.loads(results_path.read_text(encoding="utf-8"))["records"][
                "deductions"
            ]
        except (ValueError, KeyError, TypeError):
            records = []
        for record in records:
            for agreement_id in record.get("agreement_ids") or []:
                rests_on[(agreement_id, months.get(record["deduction_id"], ""))].append(
                    record["deduction_id"]
                )

    # The issues check_data_quality already finds in visits.csv, per visit.
    issues_by_visit: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for issue in scan(data_dir, root):
        if issue.get("file") == "visits.csv":
            issues_by_visit[str(issue.get("id"))].append(issue)

    flagged: list[dict[str, Any]] = []
    counts: dict[str, int] = defaultdict(int)
    oos_ticked = 0
    for visit in visits:
        visit_id, store, day = (
            visit.get("visit_id", ""),
            visit.get("store_id", ""),
            visit.get("date", ""),
        )
        month = day[:7]
        deal = deal_for(store, day) if store in known else None
        problems: list[dict[str, str]] = []
        evidence: list[dict[str, Any]] = []
        for issue in issues_by_visit.get(visit_id, []):
            kind = str(issue["kind"])
            problems.append({"kind": kind, "detail": str(issue.get("detail", ""))})
        if _true(visit.get("out_of_stock")):
            oos_ticked += 1
        if deal is not None:
            products = list(deal.products)
            if _true(visit.get("out_of_stock")):
                normal = True
                proof: list[dict[str, Any]] = []
                for product in products:
                    weeks = sales.month(store, product, month)
                    base = sales.baseline(store, product, deal.start)
                    per_week = (
                        sum(u for _w, u, _p in weeks) / len(weeks) if weeks else 0.0
                    )
                    if (
                        not weeks
                        or any(u <= 0 for _w, u, _p in weeks)
                        or (base and per_week < NORMAL_SHARE * base)
                    ):
                        normal = False
                        break
                    week, units, price = weeks[0]
                    proof.append(
                        _cite(
                            week, store, product, units, price, list_price.get(product)
                        )
                    )
                if normal and proof:
                    problems.append(
                        {
                            "kind": "oos_but_selling",
                            "detail": f"{len(proof)} deal products sold every week of {month}",
                        }
                    )
                    evidence += proof
            if "price_cut" in deal.mechanic.split("+"):
                notes = visit.get("rep_notes", "")
                seen = _true(visit.get("promo_price_seen")) and not notes_cancel_price(
                    notes
                )
                full: list[dict[str, Any]] = []
                discounted: list[dict[str, Any]] = []
                all_discounted = True
                for product in products:
                    lp = list_price.get(product)
                    weeks = sales.month(store, product, month)
                    if lp is None or not weeks:
                        all_discounted = False
                        continue
                    for week, units, price in weeks:
                        line = _cite(week, store, product, units, price, lp)
                        if price >= lp:
                            full.append(line)
                            all_discounted = False
                        else:
                            discounted.append(line)
                if seen and full:
                    problems.append(
                        {
                            "kind": "price_seen_full_price",
                            "detail": f"{len(full)} weeks at or above list price in {month}",
                        }
                    )
                    evidence += full[:4]
                elif not seen and all_discounted and discounted:
                    problems.append(
                        {
                            "kind": "price_missed_discounted",
                            "detail": f"every deal product sold below list price in {month}",
                        }
                    )
                    evidence += discounted[:4]
        if not problems:
            continue
        for problem in problems:
            counts[problem["kind"]] += 1
        flagged.append(
            {
                "visit_id": visit_id,
                "store_id": store,
                "date": day,
                "agreement_id": deal.agreement_id if deal else "",
                "mechanic": deal.mechanic if deal else "",
                "display_present": visit.get("display_present", ""),
                "promo_price_seen": visit.get("promo_price_seen", ""),
                "out_of_stock": visit.get("out_of_stock", ""),
                "shelf_share_pct": visit.get("shelf_share_pct", ""),
                "rep_notes": visit.get("rep_notes", ""),
                "rep_id": visit.get("rep_id", ""),
                "problems": problems,
                "evidence": evidence,
                "deductions": rests_on.get((deal.agreement_id, month), [])
                if deal
                else [],
            }
        )

    # Sales per product: deal weeks with no units, and price-cut weeks at full price.
    stock: list[dict[str, Any]] = []
    price_weeks = {"below_list": 0, "at_or_above_list": 0}
    for deal in agreements:
        for store in deal.stores:
            for product in deal.products:
                for week, (units, price) in sorted(
                    sales.deal_weeks(store, product, deal).items()
                ):
                    if not scope.has_month(month_of(week)):
                        continue
                    if units <= 0:
                        stock.append(
                            {
                                "agreement_id": deal.agreement_id,
                                "store_id": store,
                                "product_id": product,
                                "week": week,
                                "units": units,
                                "evidence": _cite(
                                    week,
                                    store,
                                    product,
                                    units,
                                    price,
                                    list_price.get(product),
                                ),
                            }
                        )
                    lp = list_price.get(product)
                    if "price_cut" in deal.mechanic.split("+") and lp is not None:
                        price_weeks[
                            "below_list" if price < lp else "at_or_above_list"
                        ] += 1

    flagged.sort(key=lambda row: (row["date"], row["visit_id"]))
    return {
        "checks": [
            {"kind": kind, **meta, "count": counts.get(kind, 0)}
            for kind, meta in CHECKS.items()
        ],
        "totals": {
            "visits": len(visits),
            "stores_visited": len({v.get("store_id") for v in visits}),
            "flagged": len(flagged),
            "out_of_stock_ticked": oos_ticked,
            "zero_sales_weeks": len(stock),
            "price_cut_weeks": price_weeks,
            # Deals that state a promo price or discount; none do today, so the list price is the test.
            "deals_with_promo_price": sum(
                1
                for deal in agreements
                if {"promo_price", "discount_pct"} & set(deal.quotes)
            ),
        },
        "visits": flagged,
        "stock": stock[:500],
    }
