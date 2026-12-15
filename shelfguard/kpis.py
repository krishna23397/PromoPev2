"""The KPIs page: what the deals earned, what the shops delivered, what was taken back.

Every figure is read from the same places the pipeline and the assistant read:
deductions.csv and results.json for the money, the visits (through the store-month
compliance the assistant computes) for compliance and out of stock, and
sales_weekly.csv for the sales lift. The lift mirrors build_kpis: units per week
of the deal's products in the deal's shops, during the deal, against the 8 weeks
before it started. Nothing here decides a finding.
"""

from __future__ import annotations

import datetime as dt
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import duckdb

from shelfguard.assistant.data import Data, load, scoped
from shelfguard.csvdata import money
from shelfguard.scope import EVERYTHING, Scope

BASELINE_WEEKS = 8


def _rupees(amount: float) -> int | float:
    return int(amount) if float(amount).is_integer() else round(amount, 2)


def _pct(part: float, whole: float) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def _lift(data: Data) -> dict[str, dict[str, Any]]:
    """Agreement id -> units per week before and during the deal, and the lift."""

    path = data.data_dir / "sales_weekly.csv"
    pairs = [
        (agreement.agreement_id, store, product, agreement.start, agreement.end)
        for agreement in data.agreements
        for store in agreement.stores
        for product in agreement.products
    ]
    if not path.is_file() or not pairs:
        return {}
    with duckdb.connect(":memory:") as db:
        db.execute(
            "CREATE TABLE deal (agreement_id VARCHAR, store_id VARCHAR, "
            "product_id VARCHAR, start_date DATE, end_date DATE)"
        )
        db.executemany("INSERT INTO deal VALUES (?, ?, ?, ?, ?)", pairs)
        rows = db.execute(
            f"""
            WITH sales AS (
                SELECT TRY_CAST(week AS DATE) AS week, store_id, product_id,
                       TRY_CAST(units AS DOUBLE) AS units
                FROM read_csv(?, header = true, all_varchar = true)
            ), joined AS (
                SELECT d.agreement_id, s.week, s.units,
                       CASE WHEN s.week BETWEEN d.start_date AND d.end_date THEN 'during'
                            WHEN s.week >= d.start_date - INTERVAL {BASELINE_WEEKS} WEEK
                                 AND s.week < d.start_date THEN 'before' END AS phase
                FROM sales s JOIN deal d USING (store_id, product_id)
                WHERE s.week IS NOT NULL AND s.units >= 0
            )
            SELECT agreement_id, phase, SUM(units), COUNT(DISTINCT week)
            FROM joined WHERE phase IS NOT NULL
            GROUP BY agreement_id, phase
            """,
            [str(path)],
        ).fetchall()
    out: dict[str, dict[str, Any]] = defaultdict(dict)
    for agreement_id, phase, units, weeks in rows:
        out[agreement_id][phase] = (units or 0) / weeks if weeks else 0.0
    lift = {}
    for agreement_id, phases in out.items():
        before, during = phases.get("before"), phases.get("during")
        lift[agreement_id] = {
            "before_per_week": round(before, 1) if before is not None else None,
            "during_per_week": round(during, 1) if during is not None else None,
            "lift_pct": round(100 * (during - before) / before, 1)
            if before and during is not None
            else None,
        }
    return lift


def kpi_report(
    data_dir: Path, results_path: Path, scope: Scope = EVERYTHING
) -> dict[str, Any]:
    """Every KPI for the master filter's retailers and months (the whole data by default)."""
    data = scoped(load(data_dir, results_path), scope)
    results = data.results

    # Money: what the retailers took, and where each line went
    retailer = {
        key: {
            "retailer_id": key,
            "retailer": data.retailer_name(key),
            "lines": 0,
            "deducted": 0.0,
            "filed": 0.0,
            "analyst": 0.0,
            "valid": 0.0,
        }
        for key in sorted({d.retailer_id for d in data.deductions})
    }
    routes: Counter[str] = Counter()
    for deduction in data.deductions:
        row = retailer[deduction.retailer_id]
        row["lines"] += 1
        row["deducted"] += deduction.amount
        result = results.get(deduction.deduction_id)
        if not result:
            continue
        route = result.get("route", "")
        routes[route] += 1
        disputable = money(str(result.get("disputable_amount") or 0))
        if route == "auto_filed":
            row["filed"] += disputable
        elif route == "analyst":
            row["analyst"] += disputable or deduction.amount
        elif route == "none":
            row["valid"] += deduction.amount

    # Compliance and out of stock, per retailer and per month
    months_by_retailer: dict[str, list] = defaultdict(list)
    months_by_deal: dict[str, list] = defaultdict(list)
    by_month: dict[str, list] = defaultdict(list)
    for item in data.store_months:
        months_by_retailer[item.retailer_id].append(item)
        months_by_deal[item.agreement_id].append(item)
        by_month[item.month].append(item)
    visits: Counter[str] = Counter()
    oos: Counter[str] = Counter()
    for visit in data.visits:
        key = data.stores.get(visit.store_id, {}).get("retailer_id", "")
        visits[key] += 1
        oos[key] += 1 if visit.out_of_stock else 0

    lift = _lift(data)
    deals = []
    for agreement in sorted(data.agreements, key=lambda a: a.agreement_id):
        items = months_by_deal.get(agreement.agreement_id, [])
        deals.append(
            {
                "agreement_id": agreement.agreement_id,
                "retailer": data.retailer_name(agreement.retailer_id),
                "mechanic": agreement.mechanic,
                "start": agreement.start.isoformat(),
                "end": agreement.end.isoformat(),
                "fee_inr": agreement.fee,
                "stores": len(agreement.stores),
                "compliance_pct": _pct(sum(i.complied for i in items), len(items)),
                **lift.get(
                    agreement.agreement_id,
                    {
                        "before_per_week": None,
                        "during_per_week": None,
                        "lift_pct": None,
                    },
                ),
            }
        )

    lifts = {}
    for deal in deals:
        if deal["lift_pct"] is not None:
            lifts.setdefault(deal["retailer"], []).append(deal["lift_pct"])
    retailers = []
    for key, row in retailer.items():
        items = months_by_retailer.get(key, [])
        disputed = row["filed"] + row["analyst"]
        retailers.append(
            {
                "retailer_id": key,
                "retailer": row["retailer"],
                "lines": row["lines"],
                "deducted_inr": _rupees(row["deducted"]),
                "filed_inr": _rupees(row["filed"]),
                "analyst_inr": _rupees(row["analyst"]),
                "valid_inr": _rupees(row["valid"]),
                "unearned_pct": _pct(disputed, row["deducted"]),
                "compliance_pct": _pct(sum(i.complied for i in items), len(items)),
                "store_months": len(items),
                "oos_rate_pct": _pct(oos[key], visits[key]),
                "median_lift_pct": round(statistics.median(lifts[row["retailer"]]), 1)
                if lifts.get(row["retailer"])
                else None,
            }
        )
    retailers.sort(key=lambda r: -float(r["deducted_inr"]))

    stores: dict[str, list] = defaultdict(list)
    for item in data.store_months:
        stores[item.store_id].append(item)
    weakest = []
    for store_id, items in stores.items():
        failed = [i for i in items if not i.complied]
        if not failed:
            continue
        weakest.append(
            {
                "store_id": store_id,
                "retailer": data.retailer_name(items[0].retailer_id),
                "region": data.stores.get(store_id, {}).get("region", ""),
                "months_failed": len(failed),
                "months_checked": len(items),
                "compliance_pct": _pct(len(items) - len(failed), len(items)),
                "out_of_stock_months": sum(
                    1 for i in failed if i.out_of_stock * 2 > i.visits
                ),
            }
        )
    weakest.sort(
        key=lambda r: (-r["months_failed"], r["compliance_pct"], r["store_id"])
    )

    deducted = sum(d.amount for d in data.deductions)
    filed = sum(r["filed"] for r in retailer.values())
    analyst = sum(r["analyst"] for r in retailer.values())
    all_lifts = [d["lift_pct"] for d in deals if d["lift_pct"] is not None]
    return {
        "as_of_date": data.meta.get("as_of_date"),
        "scored": bool(results),
        "headline": {
            "deducted_inr": _rupees(deducted),
            "lines": len(data.deductions),
            "filed_inr": _rupees(filed),
            "filed_lines": routes["auto_filed"],
            "analyst_inr": _rupees(analyst),
            "analyst_lines": routes["analyst"],
            "unearned_pct": _pct(filed + analyst, deducted),
            "compliance_pct": _pct(
                sum(i.complied for i in data.store_months), len(data.store_months)
            ),
            "store_months": len(data.store_months),
            "oos_rate_pct": _pct(sum(oos.values()), sum(visits.values())),
            "visits": sum(visits.values()),
            "median_lift_pct": round(statistics.median(all_lifts), 1)
            if all_lifts
            else None,
            "deals_with_lift": len(all_lifts),
            # Deals that began when the sales history begins: no weeks before to compare
            "deals_without_baseline": sum(
                1
                for d in deals
                if d["before_per_week"] is None and d["during_per_week"] is not None
            ),
            "deals": len(deals),
        },
        "retailers": retailers,
        "months": [
            {
                "month": month,
                "store_months": len(items),
                "compliance_pct": _pct(sum(i.complied for i in items), len(items)),
            }
            for month, items in sorted(by_month.items())
        ],
        "deals": deals,
        "weakest_stores": weakest[:12],
        "baseline_weeks": BASELINE_WEEKS,
        "generated": dt.datetime.now().isoformat(timespec="seconds"),
    }
