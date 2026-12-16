"""The tool registry. Every tool: a name, the mode it serves, what it does, its
arguments, whether it writes, and a pure function over the loaded data.

Boundaries: a tool reads only the allowed files of the data folder (data.py
ALLOWED_FILES), the agreements, results.json and the research outputs. Only
`set_rule` writes, only in Inspect mode, and only through rules_config, which
validates the value. No tool opens `_key/`, the network, or a path from a user.
"""

from __future__ import annotations

import csv
import json
import math
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from shelfguard.agreements import parse_terms
from shelfguard.assistant.data import Data, contradiction
from shelfguard.assistant.sql import QueryRefused, run_query, schema_text
from shelfguard.csvdata import money
from shelfguard.quality import KINDS, scan, summarise
from shelfguard.rules_config import get_rule, load_rules, set_rule, version

REGISTRY_VERSION = "tools-v12"


@dataclass
class Ctx:
    data: Data
    root: Path
    results_path: Path
    search: Callable[[str, int], list[dict[str, Any]]]
    dashboard: Callable[[], dict[str, Any]]


@dataclass
class Tool:
    name: str
    mode: str  # ask | inspect | both
    description: str
    args: dict[str, str]
    fn: Callable[[Ctx, dict[str, Any]], dict[str, Any]]
    writes: bool = False
    keywords: tuple[str, ...] = ()
    examples: tuple[str, ...] = field(default_factory=tuple)

    def allowed(self, mode: str) -> bool:
        return self.mode in (mode, "both")

    def line(self) -> str:
        args = (
            ", ".join(f"{name}: {kind}" for name, kind in self.args.items()) or "none"
        )
        return f"- {self.name}({args}): {self.description}"


def _result(
    title: str,
    text: str,
    rows: list[dict[str, Any]] | None = None,
    *,
    chart: dict[str, Any] | None = None,
    citations: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    return {
        "title": title,
        "text": text,
        "rows": rows or [],
        "chart": chart,
        "citations": citations or [],
    }


def _top(args: dict[str, Any], default: int = 10) -> int:
    return int(args.get("top_n") or default)


def _retailer_filter(ctx: Ctx, args: dict[str, Any]) -> str:
    return str(args.get("retailer_id") or "")


# ---------------------------------------------------------------- Ask ShelfGuard


def noncompliant_stores(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    data = ctx.data
    retailer = _retailer_filter(ctx, args)
    failed: dict[str, list] = defaultdict(list)
    total: Counter[str] = Counter()
    for row in data.store_months:
        if retailer and row.retailer_id != retailer:
            continue
        total[row.store_id] += 1
        if not row.complied:
            failed[row.store_id].append(row)
    rows = []
    for store_id, items in failed.items():
        store = data.stores.get(store_id, {})
        rows.append(
            {
                "store_id": store_id,
                "retailer": data.retailer_name(items[0].retailer_id),
                "region": store.get("region", ""),
                "months_failed": len(items),
                "months_checked": total[store_id],
                "compliance_pct": round(100 * (1 - len(items) / total[store_id]), 1),
                "deals": "|".join(sorted({item.agreement_id for item in items})),
            }
        )
    rows.sort(
        key=lambda row: (-row["months_failed"], row["compliance_pct"], row["store_id"])
    )
    rows = rows[: _top(args)]
    scope = f" for {data.retailer_name(retailer)}" if retailer else ""
    text = (
        f"{len(failed)} shops{scope} missed the agreed mechanic in at least one deal-month "
        f"(more than half the visits must show it and no more than half may be out of stock). "
        + (
            f"Worst: {rows[0]['store_id']} ({rows[0]['retailer']}), failed {rows[0]['months_failed']} of {rows[0]['months_checked']} months."
            if rows
            else ""
        )
    )
    return _result(
        "Top stores where compliance is not met",
        text,
        rows,
        chart={
            "type": "bar",
            "x": "store_id",
            "y": "months_failed",
            "label": "deal-months failed",
        },
        citations=[{"source": "visits.csv", "id": row["store_id"]} for row in rows[:5]],
    )


def rupees(amount: float) -> int | float:
    """A sum of amounts, without float noise: whole rupees as an int, else to the paisa."""

    value = round(amount, 2)
    return int(value) if value.is_integer() else value


def partial_disputes(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    data = ctx.data
    if not data.results:
        return _result(
            "Partial disputes", "No results yet: run the use case first (make eval)."
        )
    retailer_of = {item.deduction_id: item.retailer_id for item in data.deductions}
    totals: dict[str, float] = defaultdict(float)
    counts: Counter[str] = Counter()
    lines: dict[str, list[str]] = defaultdict(list)
    for row in data.results.values():
        if row.get("finding") != "partial":
            continue
        retailer = retailer_of.get(row["deduction_id"], "")
        if args.get("retailer_id") and retailer != args["retailer_id"]:
            continue
        totals[retailer] += money(str(row.get("disputable_amount") or 0))
        counts[retailer] += 1
        lines[retailer].append(row["deduction_id"])
    rows = [
        {
            "retailer_id": retailer,
            "retailer": data.retailer_name(retailer),
            "partial_lines": counts[retailer],
            "partial_inr": rupees(totals[retailer]),
            "deductions": "|".join(lines[retailer][:6]),
        }
        for retailer in sorted(totals, key=lambda item: -totals[item])
    ]
    text = (
        "A partial dispute claws back only the amount above the agreed fee; the earned part stays. "
        + (
            f"{len(rows)} retailers have one, INR {rupees(sum(totals.values())):,} in total. "
            f"Largest: {rows[0]['retailer']} with INR {rows[0]['partial_inr']:,} over {rows[0]['partial_lines']} lines."
            if rows
            else "None in this run."
        )
    )
    return _result(
        "Retailers with a partial dispute amount",
        text,
        rows,
        chart={
            "type": "bar",
            "x": "retailer",
            "y": "partial_inr",
            "label": "INR over the fee",
        },
        citations=[
            {"source": "results.json", "id": line}
            for row in rows[:3]
            for line in lines[row["retailer_id"]][:2]
        ],
    )


def sales_vs_visits(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    data = ctx.data
    retailer = _retailer_filter(ctx, args)
    visits: Counter[str] = Counter(visit.store_id for visit in data.visits)
    units: Counter[str] = Counter(
        {
            store_id: amount
            for store_id, amount in data.sales_units.items()
            if store_id in data.stores
        }
    )
    stores = [
        store_id
        for store_id in set(visits) | set(units)
        if store_id in data.stores
        and (not retailer or data.stores[store_id].get("retailer_id") == retailer)
    ]
    rows = sorted(
        (
            {
                "store_id": store_id,
                "retailer": data.retailer_name(
                    data.stores[store_id].get("retailer_id", "")
                ),
                "visits": visits[store_id],
                "units": units[store_id],
            }
            for store_id in stores
        ),
        key=lambda row: -row["units"],
    )
    xs = [row["visits"] for row in rows]
    ys = [row["units"] for row in rows]
    r = _pearson(xs, ys)
    text = (
        f"{len(rows)} shops. Correlation between visits and units sold: r = {r:.2f}. "
        "Visits are from visits.csv; units from sales_weekly.csv (rows with unknown shops or negative units left out). "
        "Shops are visited because they are in a deal, and deal shops sell more, so the link is not cause and effect."
    )
    return _result(
        "Sales vs store visits",
        text,
        rows[: max(_top(args, 40), 10)],
        chart={
            "type": "scatter",
            "x": "visits",
            "y": "units",
            "label": "store",
            "id": "store_id",
            # The table shows the top shops; the scatter plots every shop
            "points": [
                {
                    "store_id": row["store_id"],
                    "visits": row["visits"],
                    "units": row["units"],
                }
                for row in rows
            ],
        },
        citations=[
            {"source": "sales_weekly.csv", "id": "units by store"},
            {"source": "visits.csv", "id": "visits by store"},
        ],
    )


def _pearson(xs: list[int], ys: list[int]) -> float:
    if len(xs) < 3:
        return 0.0
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    vx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    vy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return cov / (vx * vy) if vx and vy else 0.0


def out_of_stock(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    data = ctx.data
    retailer = _retailer_filter(ctx, args)
    total: Counter[str] = Counter()
    oos: Counter[str] = Counter()
    for visit in data.visits:
        store = data.stores.get(visit.store_id)
        if store is None or (retailer and store.get("retailer_id") != retailer):
            continue
        total[visit.store_id] += 1
        if visit.out_of_stock:
            oos[visit.store_id] += 1
    rows = [
        {
            "store_id": store_id,
            "retailer": data.retailer_name(
                data.stores[store_id].get("retailer_id", "")
            ),
            "out_of_stock_visits": oos[store_id],
            "visits": total[store_id],
            "oos_rate_pct": round(100 * oos[store_id] / total[store_id], 1),
        }
        for store_id in oos
    ]
    rows.sort(key=lambda row: (-row["out_of_stock_visits"], -row["oos_rate_pct"]))
    rows = rows[: _top(args)]
    text = (
        f"{sum(oos.values())} of {sum(total.values())} visits found the product out of stock, in {len(oos)} shops. "
        "A shop that is out of stock on more than half its visits fails the deal for that month."
    )
    return _result(
        "Shops out of stock most often",
        text,
        rows,
        chart={
            "type": "bar",
            "x": "store_id",
            "y": "out_of_stock_visits",
            "label": "out-of-stock visits",
        },
    )


def retailer_compliance(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    data = ctx.data
    per_retailer: dict[str, list] = defaultdict(list)
    for row in data.store_months:
        per_retailer[row.retailer_id].append(row)
    rows = []
    for retailer, items in per_retailer.items():
        complied = sum(1 for item in items if item.complied)
        by_store: dict[str, list] = defaultdict(list)
        for item in items:
            by_store[item.store_id].append(item)
        weakest = sorted(
            by_store.items(),
            key=lambda pair: (
                sum(1 for item in pair[1] if item.complied) / len(pair[1]),
                pair[0],
            ),
        )[: int(args.get("top_n") or 3)]
        rows.append(
            {
                "retailer_id": retailer,
                "retailer": data.retailer_name(retailer),
                "compliance_pct": round(100 * complied / len(items), 1),
                "store_months": len(items),
                "weakest_stores": ", ".join(
                    f"{store} ({round(100 * sum(1 for i in rows_ if i.complied) / len(rows_))}%)"
                    for store, rows_ in weakest
                ),
            }
        )
    rows.sort(key=lambda row: row["compliance_pct"])
    text = "Retailers from least to most compliant, with their weakest shops. " + (
        f"Least compliant: {rows[0]['retailer']} at {rows[0]['compliance_pct']}%."
        if rows
        else ""
    )
    return _result(
        "Retailers and their least compliant stores",
        text,
        rows,
        chart={
            "type": "bar",
            "x": "retailer",
            "y": "compliance_pct",
            "label": "% store-months compliant",
        },
    )


def field_executives(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    data = ctx.data
    if not data.visit_reps:
        return _result(
            "Field executives",
            "There is no data on field executives here: visits.csv has no rep_id column, so no "
            "visit, sale or compliance figure can be tied to a person. Ranking reps would be a guess, "
            "so this answer gives none. Add a rep_id per visit (and field_executives.csv) to enable it.",
        )
    stats: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "visits": 0,
            "shops": set(),
            "complete": 0,
            "contradictions": 0,
            "oos": 0,
        }
    )
    for visit in data.visits:
        rep = data.visit_reps.get(visit.visit_id)
        if not rep:
            continue
        row = stats[rep]
        row["visits"] += 1
        row["shops"].add(visit.store_id)
        complete = (
            visit.display_present is not None
            and visit.promo_price_seen is not None
            and visit.shelf_share_pct is not None
            and bool(visit.rep_notes.strip())
        )
        row["complete"] += int(complete)
        row["contradictions"] += int(contradiction(visit))
        row["oos"] += int(visit.out_of_stock)
    most = max((row["visits"] for row in stats.values()), default=1)
    rows = []
    for rep, row in stats.items():
        completeness = row["complete"] / row["visits"]
        clean = 1 - row["contradictions"] / row["visits"]
        score = 100 * (0.5 * completeness + 0.3 * clean + 0.2 * row["visits"] / most)
        info = data.reps.get(rep, {})
        rows.append(
            {
                "rep_id": rep,
                "name": info.get("name", ""),
                "region": info.get("region", ""),
                "visits": row["visits"],
                "shops": len(row["shops"]),
                "complete_pct": round(100 * completeness, 1),
                "contradictions": row["contradictions"],
                "oos_reported": row["oos"],
                "score": round(score, 1),
            }
        )
    rows.sort(key=lambda row: -row["score"])
    best = rows[0]
    text = (
        f"Best store visits: {best['name']} ({best['rep_id']}, {best['region']}) with score {best['score']}: "
        f"{best['visits']} visits across {best['shops']} shops, {best['complete_pct']}% fully recorded, "
        f"{best['contradictions']} notes that contradict the checkbox. "
        "Score = 50% complete records + 30% no contradictions + 20% volume."
    )
    return _result(
        "Field executives by quality of store visits",
        text,
        rows[: _top(args)],
        chart={
            "type": "bar",
            "x": "rep_id",
            "y": "score",
            "label": "visit quality score",
        },
        citations=[
            {"source": "visits.csv", "id": "rep_id"},
            {"source": "field_executives.csv", "id": best["rep_id"]},
        ],
    )


def dispute_summary(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    data = ctx.data
    if not data.results:
        return _result(
            "Disputes", "No results yet: run the use case first (make eval)."
        )
    retailer_of = {item.deduction_id: item.retailer_id for item in data.deductions}
    retailer = _retailer_filter(ctx, args)
    routes: Counter[str] = Counter()
    reasons: Counter[str] = Counter()
    money_by_route: dict[str, float] = defaultdict(float)
    for row in data.results.values():
        if retailer and retailer_of.get(row["deduction_id"]) != retailer:
            continue
        routes[row["route"]] += 1
        reasons[row["reason"] or row["finding"]] += 1
        money_by_route[row["route"]] += money(str(row.get("disputable_amount") or 0))
    rows = [
        {
            "route": route,
            "lines": count,
            "disputable_inr": rupees(money_by_route[route]),
        }
        for route, count in routes.most_common()
    ]
    rows += [
        {"reason": reason, "lines": count} for reason, count in reasons.most_common()
    ]
    text = (
        f"Filed automatically: {routes['auto_filed']} lines, INR {rupees(money_by_route['auto_filed']):,}. "
        f"Analyst queue: {routes['analyst']} (INR {rupees(money_by_route['analyst']):,} above the limit). "
        f"Held for REVIEW DATA: {routes['review_data']}. Valid, left alone: {routes['none']}."
    )
    return _result(
        "Dispute summary",
        text,
        rows,
        chart={"type": "bar", "x": "route", "y": "lines", "label": "lines"},
    )


def deduction_detail(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    deduction_id = str(args.get("deduction_id") or "")
    row = ctx.data.results.get(deduction_id)
    if row is None:
        return _result(
            "Deduction",
            f"No result for {deduction_id or 'that line'}. Name it like D014.",
        )
    evidence = row.get("evidence") or []
    text = (
        f"{deduction_id}: {row['finding']}"
        + (f" ({row['reason']})" if row.get("reason") else "")
        + f", disputable INR {row.get('disputable_amount', 0):,}, route {row['route']}. "
        + (row.get("analyst_brief") or "")
    )
    rows = [
        {"source": item["source"], "id": item["id"], "quote": item.get("quote") or ""}
        for item in evidence
    ]
    if row.get("sales_context"):
        rows.append(
            {"source": "sales_weekly", "id": "lift", "quote": row["sales_context"]}
        )
    if row.get("data_quality"):
        rows.append(
            {"source": "data_quality", "id": "issue", "quote": row["data_quality"]}
        )
    return _result(
        f"Deduction {deduction_id}",
        text,
        rows,
        citations=[{"source": item["source"], "id": item["id"]} for item in evidence],
    )


def analyst_queue(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    retailer_of = {item.deduction_id: item.retailer_id for item in ctx.data.deductions}
    retailer = _retailer_filter(ctx, args)
    rows = [
        {
            "deduction_id": row["deduction_id"],
            "retailer": ctx.data.retailer_name(
                retailer_of.get(row["deduction_id"], "")
            ),
            "route": row["route"],
            "finding": row["finding"],
            "reason": row["reason"],
            "amount_inr": row.get("disputable_amount", 0),
            "brief": (row.get("analyst_brief") or "")[:220],
        }
        for row in ctx.data.results.values()
        if row["route"] in ("analyst", "review_data")
        and (not retailer or retailer_of.get(row["deduction_id"]) == retailer)
    ]
    rows.sort(
        key=lambda row: (
            row["route"] != "review_data",
            -money(str(row["amount_inr"] or 0)),
        )
    )
    return _result(
        "What needs a person",
        f"{len(rows)} lines need a person: {sum(1 for r in rows if r['route'] == 'review_data')} held for REVIEW DATA, "
        f"{sum(1 for r in rows if r['route'] == 'analyst')} in the analyst queue. Each has a brief.",
        rows[: _top(args, 15)],
    )


def store_profile(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    store_id = str(args.get("store_id") or "")
    store = ctx.data.stores.get(store_id)
    if store is None:
        return _result(
            "Store",
            f"{store_id or 'That store'} is not on the store list. Name it like S025.",
        )
    months = [row for row in ctx.data.store_months if row.store_id == store_id]
    rows = [
        {
            "month": row.month,
            "deal": row.agreement_id,
            "mechanic": row.mechanic,
            "visits": row.visits,
            "shown": row.shown,
            "out_of_stock": row.out_of_stock,
            "complied": row.complied,
        }
        for row in sorted(months, key=lambda item: (item.month, item.agreement_id))
    ]
    complied = sum(1 for row in months if row.complied)
    text = (
        f"{store_id} ({ctx.data.retailer_name(store.get('retailer_id', ''))}, {store.get('region')}, cluster {store.get('cluster')}): "
        f"{len(months)} deal-months visited, {complied} compliant."
    )
    return _result(f"Store {store_id}", text, rows)


def agreement_terms(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    agreement_id = str(args.get("agreement_id") or "")
    agreement = next(
        (item for item in ctx.data.agreements if item.agreement_id == agreement_id),
        None,
    )
    if agreement is None:
        return _result(
            "Agreement",
            f"{agreement_id or 'That deal'} is not a parsed agreement. Name it like A014.",
        )
    amended = sorted(
        stem
        for stem in ctx.data.agreement_text
        if stem.upper().startswith(f"{agreement_id}_AMEND_")
    )
    deciding = sorted(
        {file for file in agreement.file_for.values() if "_amend_" in file}
    )
    rows = [
        {"term": key, "file": value}
        for key, value in sorted(agreement.file_for.items())
    ]
    text = (
        f"{agreement_id} ({agreement.promo_code}) with {ctx.data.retailer_name(agreement.retailer_id)}: {agreement.mechanic}, "
        f"{agreement.start} to {agreement.end}, fee INR {agreement.fee:,}/month, threshold {agreement.threshold_pct}%, "
        f"{len(agreement.stores)} shops. Amendments: {', '.join(amended) or 'none'}"
        + (
            f"; terms still set by {', '.join(deciding)}."
            if amended and deciding != amended
            else "."
        )
    )
    return _result(
        f"Agreement {agreement_id}",
        text,
        rows,
        citations=[{"source": "agreements", "id": agreement_id}]
        + [{"source": "agreements", "id": item} for item in amended],
    )


def search(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query") or "")
    hits = ctx.search(query, int(args.get("top_n") or 4))
    if not hits:
        return _result(
            "Search", f"Nothing in the agreements or the docs matches '{query}'."
        )
    text = " | ".join(f"[{hit['source']}] {hit['text'][:240]}" for hit in hits[:3])
    return _result(
        "Search: agreements and docs",
        text,
        [
            {key: hit[key] for key in ("source", "title", "score", "why")}
            for hit in hits
        ],
        citations=[{"source": hit["source"], "id": hit["id"]} for hit in hits],
    )


# ------------------------------------------------------------ Inspect ShelfGuard


def rules_in_use(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    rules = load_rules(ctx.root)
    findings = rules["findings"]
    rows = [
        {"rule": "matching.method", "value": rules["matching"]["method"]},
        {
            "rule": "matching.guard_references",
            "value": rules["matching"]["guard_references"],
        },
        {
            "rule": "auto_file_limit_inr",
            "value": rules["auto_file_limit_inr"]
            or ctx.data.meta.get("params", {}).get("auto_file_limit_inr"),
        },
        {"rule": "findings.check_order", "value": " > ".join(findings["check_order"])},
        {
            "rule": "findings.disabled_checks",
            "value": ", ".join(findings["disabled_checks"]) or "none",
        },
        {"rule": "findings.coverage_min", "value": findings["coverage_min"]},
        {"rule": "findings.mechanic_majority", "value": findings["mechanic_majority"]},
        {"rule": "findings.out_of_stock_max", "value": findings["out_of_stock_max"]},
        {
            "rule": "findings.notes_cancel_checkbox",
            "value": findings["notes_cancel_checkbox"],
        },
        {"rule": "data_quality.gate", "value": rules["data_quality"]["gate"]},
        {
            "rule": "data_quality.hold_severities",
            "value": ", ".join(rules["data_quality"]["hold_severities"]),
        },
        {
            "rule": "agent.enabled / case_cap",
            "value": f"{rules['agent']['enabled']} / {rules['agent']['case_cap']}",
        },
    ]
    text = (
        f"Rules version {version(rules)} from usecase/rules.yaml. A deduction is matched by the codes it names "
        f"({rules['matching']['method']}), then the checks run in order and the first that fails decides: "
        f"{', '.join(findings['check_order'])}. Change one with: set <rule> <value> "
        "(for example: set data_quality.gate true)."
    )
    return _result(
        "Rules in use",
        text,
        rows,
        citations=[{"source": "usecase/rules.yaml", "id": version(rules)}],
    )


def change_rule(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    key = str(args.get("key") or "")
    value = args.get("value")
    if not key or value is None:
        return rules_in_use(ctx, {})
    try:
        rules = set_rule(key, value, ctx.root)
    except (ValueError, KeyError, TypeError) as exc:
        return _result("Rule not changed", str(exc))
    return _result(
        "Rule changed",
        f"{key} is now {get_rule(rules, key)!r} (rules version {version(rules)}). "
        "The next run (Run in the desk, or make eval) uses it; the chat's cache is invalidated.",
        [{"rule": key, "value": get_rule(rules, key)}],
    )


def _quality_rows(ctx: Ctx) -> list[dict[str, Any]]:
    return scan(ctx.data.data_dir, ctx.root)


def amendment_gaps(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    issues = [
        row
        for row in _quality_rows(ctx)
        if row["kind"].startswith("amendment_")
        or row["kind"] == "agreement_missing_fields"
    ]
    rules = load_rules(ctx.root)["data_quality"]
    rows = [
        {
            "file": row["file"],
            "kind": row["kind"],
            "detail": row["detail"],
            "impact": row["impact"],
        }
        for row in issues
    ]
    text = (
        f"{len(rows)} agreements or amendments lack a mandatory field. A base agreement must state "
        f"{', '.join(rules['required_agreement_fields'])}; an amendment must state "
        f"{', '.join(rules['required_amendment_fields'])}."
        if rows
        else "Every agreement and amendment states the mandatory fields."
    )
    return _result(
        "Agreements and amendments missing mandatory fields",
        text,
        rows,
        citations=[{"source": row["file"], "id": row["kind"]} for row in rows[:6]],
    )


_TERM_NAMES = {
    "stores": "stores",
    "cluster": "cluster",
    "compliance_threshold_pct": "threshold %",
    "monthly_fee_inr": "monthly fee INR",
    "start_date": "start",
    "end_date": "end",
    "mechanic": "mechanic",
    "shelf_share_pct": "shelf share %",
    "products": "products",
    "promo_code": "promo code",
}


def amendment_changes(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    """Every amendment, the terms it changes, and whether a later one replaced them."""

    wanted = str(args.get("agreement_id") or "")
    order = ctx.data.date_order
    effective = {view.agreement_id: view for view in ctx.data.agreements}
    rows = []
    for stem in sorted(ctx.data.agreement_text):
        if "_amend_" not in stem.lower():
            continue
        base = stem.split("_")[0].upper()
        if wanted and base != wanted:
            continue
        terms, _ = parse_terms(ctx.data.agreement_text[stem], order)
        view = effective.get(base)
        for key, label in _TERM_NAMES.items():
            if key not in terms:
                continue
            value = terms[key]
            rows.append(
                {
                    "agreement_id": base,
                    "amendment": stem,
                    "term": label,
                    "new_value": value.replace("|", ", ")[:80],
                    "in_force": "yes"
                    if view is not None and view.file_for.get(key) == stem
                    else "replaced later",
                }
            )
    amended = sorted({row["agreement_id"] for row in rows})
    files = sorted({row["amendment"] for row in rows})
    text = (
        f"{len(amended)} agreements were amended, in {len(files)} amendment files"
        + (f": {', '.join(amended[:40])}" if amended else "")
        + ". Each row is one term an amendment changed; 'replaced later' means a "
        "later amendment of the same agreement changed it again."
    )
    return _result(
        "Amendments and what they changed",
        text,
        rows,
        citations=[
            {"source": f"agreements/{name}.md", "id": name} for name in files[:6]
        ],
    )


def data_quality(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    issues = _quality_rows(ctx)
    wanted = str(args.get("file") or "")
    if wanted:
        issues = [row for row in issues if wanted in row["file"]]
    summary = summarise(issues)
    gate = load_rules(ctx.root)["data_quality"]["gate"]
    held = sum(1 for row in ctx.data.results.values() if row["route"] == "review_data")
    touched = sum(1 for row in ctx.data.results.values() if row.get("data_quality"))
    errors = sum(1 for row in issues if row["severity"] == "error")
    text = (
        f"{len(issues)} issues ({errors} errors) across {len({row['file'].split('/')[0] for row in issues})} files. "
        f"{touched} deductions rest on data with an error-level issue. "
        f"The gate is {'on' if gate else 'off'}: "
        + (
            f"{held} of them are held for REVIEW DATA."
            if gate
            else "every row is allowed and the issues are highlighted. Turn it on with: set data_quality.gate true"
        )
    )
    return _result(
        "Data quality",
        text,
        summary,
        chart={"type": "bar", "x": "kind", "y": "count", "label": "issues"},
        citations=[
            {"source": row["file"], "id": str(row.get("line") or row.get("id") or "")}
            for row in issues[:6]
        ],
    )


def model_cost(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    spend = ctx.root / "runs" / "spend.csv"
    rows: list[dict[str, Any]] = []
    if spend.exists():
        with spend.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))[-10:]
    total = sum(float(row.get("cost_usd") or 0) for row in rows)
    calls = sum(int(float(row.get("model_calls") or 0)) for row in rows)
    chat = ctx.dashboard()
    text = (
        f"Last {len(rows)} pipeline runs: {calls} model calls, ${total:.4f}. "
        f"Chat: {chat.get('questions', 0)} answers, {chat.get('model_calls', 0)} model calls, "
        f"${chat.get('cost_usd', 0):.4f}, cache hit rate {chat.get('cache_hit_rate', 0):.0%}. "
        "The finding rules never call a model; a model is only used for the cascade matcher, "
        "the investigation agent (capped), and the chat planner."
    )
    return _result("Model cost", text, rows)


def match_routing(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    """Agentic matching: who answers each line for free, how sure, and what needs the model."""

    from shelfguard.match_router import route_all, summary

    rules = load_rules(ctx.root)
    threshold = float(rules["matching"]["llm_threshold"])
    routes = route_all(ctx.data.deductions, ctx.data.agreements, threshold=threshold)
    wanted = str(args.get("deduction_id") or "").upper()
    if wanted:
        picked = [route for route in routes if route.deduction_id == wanted]
        if not picked:
            return _result("Match routing", f"No deduction {wanted} in this data.")
        route = picked[0]
        who = {
            "rules": "the rules",
            "fuzzy": "fuzzy reading, for free",
            "model": "the model, once approved",
        }[route.answered_by]
        text = (
            f"{route.deduction_id} '{route.reference_text}': literal read "
            f"{route.literal or ['nothing']}, normalized {route.normalized or ['nothing']}, "
            f"fuzzy {route.fuzzy or ['nothing']}. Confidence {route.confidence}: {route.reason}. "
            f"Answered by {who}: {', '.join(route.answer) or 'no agreement'}."
        )
        if route.evidence:
            text += f" Fuzzy evidence: {route.evidence}."
        return _result("How this line is matched", text, [route.as_row()])
    counts = summary(routes)
    by = dict(counts["answered_by"])  # type: ignore[call-overload]
    why = dict(counts["why"])  # type: ignore[call-overload]
    rows = [
        {
            "deduction_id": route.deduction_id,
            "reference_text": route.reference_text,
            "free_answer": "|".join(route.answer),
            "confidence": route.confidence,
            "why": route.reason,
        }
        for route in sorted(routes, key=lambda r: (r.confidence, r.deduction_id))
        if route.needs_model
    ]
    text = (
        f"Of {len(routes)} deductions, the rules answer {by.get('rules', 0)}, fuzzy answers "
        f"{by.get('fuzzy', 0)} for free, and {by.get('model', 0)} are under the "
        f"{threshold} confidence line, so only those would go to the model, and only "
        "with approval (matching.llm_approved)."
    )
    if why:
        text += " Why: " + "; ".join(f"{n} {reason}" for reason, n in why.items()) + "."
    return _result("Agentic match routing", text, rows)


def standardization_report(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    """How the raw silo exports became the standard folder (shelfguard/ingest.py)."""

    candidates = [ctx.data.data_dir / "standardize_report.json"] + sorted(
        (ctx.root / "data" / "imports").glob("standardized-*/standardize_report.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    path = next((item for item in candidates if item.exists()), None)
    if path is None:
        return _result(
            "Standardization",
            "No raw exports have been standardized yet. The data in use is already in the "
            "standard. To bring in silo exports: turn on ingest.enabled, then Configure > "
            "Standardize raw exports (or make ingest).",
        )
    report = json.loads(path.read_text(encoding="utf-8"))
    rows = []
    for item in report.get("files", []):
        methods: dict[str, int] = {}
        for mapping in item["mapping"]:
            methods[mapping["method"]] = methods.get(mapping["method"], 0) + 1
        rows.append(
            {
                "file": item["file"],
                "table": item["table"],
                "grain": item["grain"],
                "rows_in": item["rows_in"],
                "rows_out": item["rows_out"],
                "found_by": ", ".join(f"{n} {m}" for m, n in methods.items()),
                "missing": ", ".join(item["missing"]),
                "unreadable": sum(issue["count"] for issue in item["issues"]),
            }
        )
    failed = [c for c in report.get("checks", []) if c.get("status") == "fail"]
    sales = report.get("tables", {}).get("sales_weekly.csv", {})
    text = (
        f"{len(rows)} raw files from {report.get('raw')} became the standard tables in "
        f"{report.get('out')}. "
        + (
            f"{sales.get('daily_rows_rolled_up', 0):,} daily sales rows were rolled up to weeks. "
            if sales.get("daily_rows_rolled_up")
            else ""
        )
        + (
            f"{len(failed)} schema checks fail. "
            if failed
            else f"All {len(report.get('checks', []))} schema checks pass. "
        )
        + (
            f"Not recognised: {', '.join(report['unrecognised'])}. "
            if report.get("unrecognised")
            else ""
        )
        + (
            f"The model mapped fields in {report['model']['calls']} calls."
            if report.get("model", {}).get("calls")
            else "No model was used: every field was found by name, a synonym or similarity."
        )
    )
    return _result(
        "How the raw exports were standardized",
        text,
        rows,
        citations=[{"source": "standardize_report.json", "id": str(report.get("out"))}],
    )


def method_examples(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    """Why literal, normalized, fuzzy and the model fail, with real lines."""

    path = ctx.root / "research" / "method_examples.json"
    if not path.exists():
        return _result(
            "Why methods fail",
            "No report yet. Run: make method-examples (no model is called).",
        )
    report = json.loads(path.read_text(encoding="utf-8"))
    wanted = str(args.get("method") or "").lower()
    rows: list[dict[str, Any]] = []
    parts: list[str] = []
    for data in report.get("datasets", []):
        for method, entry in data["methods"].items():
            if wanted and method != wanted:
                continue
            parts.append(
                f"{method} on {data['data']} data: {entry['right']} of {entry['lines']} right"
            )
            for group in entry["causes"]:
                example = group["examples"][0]
                rows.append(
                    {
                        "data": data["data"],
                        "method": method,
                        "cause": group["cause"],
                        "lines": group["lines"],
                        "example": f"{example['deduction_id']} '{example['reference_text']}'",
                        "why": example["why"],
                    }
                )
    for miss in report.get("model_misses", []):
        if wanted in ("", "llm", "model"):
            rows.append(
                {
                    "data": "recorded run",
                    "method": f"model ({miss['run']})",
                    "cause": miss.get("failure_mode") or "",
                    "lines": 1,
                    "example": f"{miss['deduction_id']} '{miss['reference_text']}'",
                    "why": miss.get("why") or "",
                }
            )
    text = (
        "; ".join(parts) + ". Right means: " + report.get("truth", "")
        if parts
        else "No method of that name. Methods: literal, normalized, fuzzy_basic, fuzzy, agentic, model."
    )
    return _result(
        "Why each matching method fails",
        text,
        rows,
        citations=[{"source": "research/method_examples.md", "id": "line by line"}],
    )


def technique(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    path = ctx.root / "research" / "benchmark.json"
    if not path.exists():
        return _result(
            "Which technique",
            "No benchmark yet. Run: python -m research.benchmark --data-dir data/out",
        )
    report = json.loads(path.read_text(encoding="utf-8"))
    rows = [
        {
            "method": row["method"],
            "match": row.get("match_accuracy"),
            "finding": row.get("finding_accuracy"),
            "valid_filed": row.get("valid_filed"),
            "wall_s": row.get("wall_s"),
            "cpu_s": row.get("cpu_s"),
            "cost_usd": row.get("cost_usd"),
            "passed": row.get("passed"),
        }
        if row.get("ran")
        else {
            "method": row["method"],
            "match": "not run",
            "finding": row.get("why", ""),
        }
        for row in report["methods"]
    ]
    modes = "; ".join(
        f"{row['method']}: "
        + ", ".join(f"{k} ({v})" for k, v in row["failure_modes"].items())
        for row in report["methods"]
        if row.get("ran") and row.get("failure_modes")
    )
    text = (
        f"Best: {report['best']}. It passes the test at the highest accuracy for no model cost. "
        f"How the others fail: {modes or 'none'}. Every miss is in research/misses/ with its csv line."
    )
    return _result(
        "Which technique is best",
        text,
        rows,
        chart={"type": "bar", "x": "method", "y": "match", "label": "match accuracy"},
        citations=[{"source": "research/benchmark.md", "id": report["best"]}],
    )


def data_lineage(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    import yaml

    rows = []
    for manifest in sorted((ctx.root / "blocks").glob("*/manifest.yaml")):
        spec = yaml.safe_load(manifest.read_text(encoding="utf-8"))
        rows.append(
            {
                "block": spec["name"],
                "reads": ", ".join(str(item) for item in spec.get("data_needed") or []),
                "writes": ", ".join(str(item) for item in spec.get("writes") or [])
                or "-",
            }
        )
    text = (
        "Every file is used. deductions.csv is matched to the agreements (codes, or stores + month); "
        "visits.csv decides coverage and compliance per shop and month; stores.csv resolves clusters and checks that every "
        "shop is real and belongs to the retailer; products.csv checks the promoted products; sales_weekly.csv gives the "
        "lift against the 8 weeks before each deal, joined to every finding as supporting evidence and used to flag months "
        "where the till contradicts the visits (it never decides a finding); field_executives.csv ties visits to people."
    )
    return _result("How the data is connected", text, rows)


def sales_role(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    flagged = [
        {"deduction_id": row["deduction_id"], "signal": signal[:140]}
        for row in ctx.data.results.values()
        for signal in row.get("signals") or []
    ]
    with_sales = sum(1 for row in ctx.data.results.values() if row.get("sales_context"))
    text = (
        "Weekly sales never decide a finding: the statement says the fee is earned by the visits, not the till. "
        f"They are used three ways: (1) build_kpis computes the lift per deal-month and per shop against the 8 weeks "
        f"before the deal; (2) check_proof joins that lift to every finding ({with_sales} deductions carry it) and to the "
        f"dispute pack; (3) it flags contradictions: {len(flagged)} lines where visits say the deal failed but the shop's "
        "sales rose 30%+, or the deal was kept but the till shows no lift. Those lines get an analyst brief."
    )
    return _result("How weekly sales are used", text, flagged)


def why_agentic(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    briefs = sum(1 for row in ctx.data.results.values() if row.get("analyst_brief"))
    by_agent = sum(
        1
        for row in ctx.data.results.values()
        if "[agent" in (row.get("analyst_brief") or "")
    )
    text = (
        "Deterministic where it must be, agentic where it pays. The finding is a rule: every line must get the same answer "
        "for the same data, and a model on 600 lines costs money and adds variance. Agents do the open-ended work: "
        f"(1) the investigation agent takes the lines a person must see ({briefs} here; {by_agent} written by the model) "
        "and decides which tools to call (deal terms, visits per shop, recomputed coverage, sales lift, data-quality issues) "
        "before writing the brief; (2) the cascade matcher sends only the lines the rule is unsure of to a model; "
        "(3) this chat plans which tools answer a new question. Plain Python scores a fixed file; it cannot decide, "
        "per question or per case, which evidence to open, and it cannot explain the case to an analyst."
    )
    return _result("Where we are agentic, and why", text)


def security(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    rows = [
        {
            "policy": "No answer key",
            "how": "The store refuses _key/; tools read an allow-list of files; the chat refuses questions about the key.",
        },
        {
            "policy": "Least privilege tools",
            "how": "Every tool is read-only except set_rule (Inspect only, validated).",
        },
        {
            "policy": "Prompt-injection defence",
            "how": "Steering sentences are stripped from references before any matcher or model sees them; chat inputs with injection phrases are refused.",
        },
        {
            "policy": "Grounded answers",
            "how": "Every number in a model answer must appear in a tool result, else the tool text is shown.",
        },
        {
            "policy": "Secrets",
            "how": "Only contract/model.py reads .env; outputs are scanned and secret-like strings redacted.",
        },
        {
            "policy": "Budget caps",
            "how": "MODEL_BUDGET_USD caps a run; agent case/step caps and chat tool-call caps bound spend.",
        },
        {
            "policy": "Dry run by default",
            "how": "Nothing leaves a run; dispute packs are planned, not written, unless --no-dry-run.",
        },
        {
            "policy": "Limit, not trust",
            "how": "Disputes above the limit, insufficient evidence and REVIEW DATA always go to a person.",
        },
        {
            "policy": "Audit trail",
            "how": "Every run writes runs/<time>.json; every chat answer is logged with its tools, tokens, cost and trace.",
        },
    ]
    return _result("Security policies", "See docs/SECURITY.md for the full list.", rows)


def ai_metrics(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    board = ctx.dashboard()
    if not board.get("questions"):
        return _result("AI metrics", "No questions answered yet.")
    latency = board["latency_ms"]
    text = (
        f"{board['questions']} answers: p50 {latency['p50']} ms, p95 {latency['p95']} ms; "
        f"{board['model_calls']} model calls, {board['input_tokens']}/{board['output_tokens']} tokens in/out, "
        f"${board['cost_usd']}; cache hit rate {board['cache_hit_rate']:.0%}; {board['refused']} refused, "
        f"{board['ungrounded']} ungrounded answers replaced."
    )
    rows = [{"tool": name, "calls": count} for name, count in board["tools"].items()]
    return _result(
        "AI metrics",
        text,
        rows,
        chart={"type": "bar", "x": "tool", "y": "calls", "label": "tool calls"},
    )


def store_visits(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    """Visits per shop against the months the shop is on a deal, fewest visits first
    (or most first with order=most). A deal-month with no visit cannot be checked."""
    from shelfguard.assistant.data import _months

    data = ctx.data
    retailer = _retailer_filter(ctx, args)
    most = str(args.get("order") or "").lower() in ("most", "more", "highest", "desc")
    visits: Counter[str] = Counter()
    visited: dict[str, set[str]] = defaultdict(set)
    last: dict[str, str] = {}
    reps: dict[str, set[str]] = defaultdict(set)
    for visit in data.visits:
        store_id = visit.store_id
        visits[store_id] += 1
        visited[store_id].add(visit.day.strftime("%Y-%m"))
        day = visit.day.isoformat()
        if day > last.get(store_id, ""):
            last[store_id] = day
        rep = data.visit_reps.get(visit.visit_id)
        if rep:
            reps[store_id].add(rep)
    on_deal: dict[str, set[str]] = defaultdict(set)
    for agreement in data.agreements:
        months = {month for month in _months(agreement)}
        for store_id in agreement.stores:
            on_deal[store_id] |= months
    rows = []
    for store_id, store in data.stores.items():
        if retailer and store.get("retailer_id") != retailer:
            continue
        deal_months = on_deal.get(store_id, set())
        rows.append(
            {
                "store_id": store_id,
                "retailer": data.retailer_name(store.get("retailer_id", "")),
                "region": store.get("region", ""),
                "visits": visits[store_id],
                "months_visited": len(visited[store_id]),
                "deal_months": len(deal_months),
                "months_unvisited": len(deal_months - visited[store_id]),
                "last_visit": last.get(store_id, ""),
                "reps": len(reps[store_id]),
            }
        )
    if most:
        rows.sort(key=lambda row: (-row["visits"], row["store_id"]))
    else:
        rows.sort(
            key=lambda row: (row["visits"], -row["months_unvisited"], row["store_id"])
        )
    never = sum(1 for row in rows if row["visits"] == 0)
    gaps = sum(1 for row in rows if row["months_unvisited"])
    shown = rows[: _top(args)]
    scope = f" of {data.retailer_name(retailer)}" if retailer else ""
    if shown:
        first = shown[0]
        lead = (
            f"{'Most' if most else 'Fewest'} visits: {first['store_id']} ({first['retailer']}) "
            f"with {first['visits']} visits over {first['months_visited']} months; it is on a deal "
            f"for {first['deal_months']} months, {first['months_unvisited']} of them with no visit."
        )
    else:
        lead = "No shops match."
    text = (
        f"{len(rows)} shops{scope}: {sum(visits[row['store_id']] for row in rows)} visits in all. "
        f"{never} shops were never visited, and {gaps} have a deal-month with no visit, "
        f"which the compliance check cannot judge. {lead}"
    )
    return _result(
        "Store visits",
        text,
        shown,
        chart={"type": "bar", "x": "store_id", "y": "visits", "label": "store visits"},
        citations=[
            {"source": "visits.csv", "id": row["store_id"]} for row in shown[:5]
        ],
    )


def store_coverage(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    """Every shop in stores.csv checked against every agreement's store list."""

    data = ctx.data
    retailer = _retailer_filter(ctx, args)
    covered: dict[str, list[str]] = defaultdict(list)
    for agreement in data.agreements:
        for store_id in agreement.stores:
            covered[store_id].append(agreement.agreement_id)
    rows = []
    for store_id, store in sorted(data.stores.items()):
        if retailer and store.get("retailer_id") != retailer:
            continue
        if store_id in covered:
            continue
        rows.append(
            {
                "store_id": store_id,
                "retailer": data.retailer_name(store.get("retailer_id", "")),
                "region": store.get("region", ""),
                "cluster": store.get("cluster", ""),
            }
        )
    seen = {
        "visits.csv": {v.store_id for v in data.visits},
        "sales_weekly.csv": set(data.sales_stores),
        "deductions.csv": {sid for d in data.deductions for sid in d.stores_cited},
    }
    strangers = {source: sorted(ids - set(data.stores)) for source, ids in seen.items()}
    strangers = {source: ids for source, ids in strangers.items() if ids}
    scope = f" of {data.retailer_name(retailer)}" if retailer else ""
    in_scope = sum(
        1
        for s in data.stores.values()
        if not retailer or s.get("retailer_id") == retailer
    )
    text = (
        f"{len(rows)} of {in_scope} shops{scope} in stores.csv are not named by any agreement "
        f"(store lists read after amendments)"
        + (": " + ", ".join(row["store_id"] for row in rows[:40]) if rows else "")
        + (f" and {len(rows) - 40} more (all in the table)." if len(rows) > 40 else ".")
    )
    if strangers:
        text += (
            " Shops that appear in the data but are not in stores.csv at all: "
            + "; ".join(
                f"{source}: {', '.join(ids[:10])}" for source, ids in strangers.items()
            )
            + "."
        )
    return _result(
        "Shops with no agreement",
        text,
        rows,
        citations=[{"source": "stores.csv", "id": row["store_id"]} for row in rows[:5]]
        + [{"source": "agreements", "id": a.agreement_id} for a in data.agreements[:1]],
    )


def query_data(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    """One read-only SELECT over the data, for questions no other tool answers."""

    sql = str(args.get("sql") or "")
    try:
        columns, raw, cut = run_query(ctx.data, sql)
    except QueryRefused as exc:
        return _result("Query refused", f"The query was not run: {exc}.", [])
    rows = [
        {
            column: int(value)
            if isinstance(value, float) and value.is_integer()
            else value
            for column, value in zip(columns, values, strict=True)
        }
        for values in raw
    ]
    text = (
        f"{len(rows)} row{'s' if len(rows) != 1 else ''} from the data"
        + (" (cut at 200; narrow the query)" if cut else "")
        + (": " if rows else ".")
        + "; ".join(
            ", ".join(f"{key} {value}" for key, value in row.items())
            for row in rows[:5]
        )
        + (f"; and {len(rows) - 5} more." if len(rows) > 5 else "")
    )
    return _result(
        "Data query",
        text,
        rows,
        citations=[{"source": "query", "id": sql[:200]}],
    )


REGISTRY: list[Tool] = [
    Tool(
        "noncompliant_stores",
        "ask",
        "Shops that missed the agreed mechanic, worst first",
        {"top_n": "int", "retailer_id": "optional, e.g. R03; omit for all retailers"},
        noncompliant_stores,
        keywords=(
            "compliance not met",
            "non compliant",
            "noncompliant",
            "not compliant",
            "compliance is not",
            "not met",
            "failed compliance",
            "top stores",
        ),
    ),
    Tool(
        "partial_disputes",
        "ask",
        "Retailers with partial (over-the-fee) dispute amounts",
        {"retailer_id": "optional, e.g. R03; omit for all retailers"},
        partial_disputes,
        keywords=(
            "partial dispute",
            "partial",
        ),
    ),
    Tool(
        "sales_vs_visits",
        "ask",
        "Units sold vs number of visits per shop (scatter)",
        {"retailer_id": "optional, e.g. R03; omit for all retailers", "top_n": "int"},
        sales_vs_visits,
        keywords=(
            "sales vs",
            "sales versus",
            "sales and visit",
            "sales against",
            "plot",
            "sales vs store",
        ),
    ),
    Tool(
        "out_of_stock",
        "ask",
        "Shops with the most out-of-stock visits",
        {"top_n": "int", "retailer_id": "optional, e.g. R03; omit for all retailers"},
        out_of_stock,
        keywords=("out of stock", "out-of-stock", "stockout", "oos"),
    ),
    Tool(
        "store_visits",
        "ask",
        "Visits per shop against the months it is on a deal, fewest first (order=most for most first)",
        {
            "top_n": "int",
            "order": "fewest (default) or most",
            "retailer_id": "optional, e.g. R03; omit for all retailers",
        },
        store_visits,
        keywords=(
            "fewest store visits",
            "less store visits",
            "fewer store visits",
            "lowest store visits",
            "least store visits",
            "most store visits",
            "more store visits",
            "fewest visits",
            "less visits",
            "fewer visits",
            "lowest visits",
            "least visits",
            "most visits",
            "least visited",
            "most visited",
            "not visited",
            "never visited",
            "no visits",
            "visits per store",
            "visits per shop",
            "visit count",
            "how many visits",
            "visit frequency",
            "under-visited",
            "unvisited",
        ),
    ),
    Tool(
        "retailer_compliance",
        "ask",
        "Retailers by compliance, with their least compliant shops",
        {"top_n": "int"},
        retailer_compliance,
        keywords=(
            "retailers and their",
            "retailer compliance",
            "less compliance",
            "least compliant",
            "retailers with low",
            "their top stores",
        ),
    ),
    Tool(
        "field_executives",
        "ask",
        "Field executives ranked by the quality of their store visits",
        {"top_n": "int"},
        field_executives,
        keywords=(
            "field executive",
            "field exec",
            "rep ",
            "reps",
            "merchandiser",
            "best store visit",
            "sales rep",
        ),
    ),
    Tool(
        "dispute_summary",
        "ask",
        "Totals by route and reason: filed, analyst, review data, valid",
        {"retailer_id": "optional, e.g. R03; omit for all retailers"},
        dispute_summary,
        keywords=("summary", "how much", "total", "overview", "recovered", "filed"),
    ),
    Tool(
        "analyst_queue",
        "ask",
        "Lines that need a person, with their briefs",
        {"retailer_id": "optional, e.g. R03; omit for all retailers", "top_n": "int"},
        analyst_queue,
        keywords=(
            "analyst",
            "queue",
            "review data",
            "need a person",
            "manual",
            "escalat",
        ),
    ),
    Tool(
        "deduction_detail",
        "both",
        "One deduction: finding, evidence, sales, data issues, brief",
        {"deduction_id": "D014"},
        deduction_detail,
    ),
    Tool(
        "store_profile",
        "both",
        "One shop: deal-months, visits, compliance",
        {"store_id": "S025"},
        store_profile,
    ),
    Tool(
        "agreement_terms",
        "both",
        "One deal: effective terms and which amendment set each",
        {"agreement_id": "A014"},
        agreement_terms,
    ),
    Tool(
        "search",
        "both",
        "Search the agreements and the project docs (re-ranked)",
        {"query": "text"},
        search,
        keywords=(
            "search",
            "find",
            "which agreement",
            "what does",
            "explain",
            "document",
        ),
    ),
    Tool(
        "rules_in_use",
        "inspect",
        "The rules this solution runs on",
        {},
        rules_in_use,
        keywords=(
            "rule",
            "rules",
            "what rules",
            "in what rules",
            "logic",
            "threshold",
            "configur",
        ),
    ),
    Tool(
        "set_rule",
        "inspect",
        "Change one rule in usecase/rules.yaml",
        {"key": "dotted.key", "value": "text"},
        change_rule,
        writes=True,
        keywords=(
            "set ",
            "change the rule",
            "change rule",
            "turn on",
            "turn off",
            "enable",
            "disable",
        ),
    ),
    Tool(
        "amendment_gaps",
        "inspect",
        "Agreements and amendments missing mandatory fields",
        {},
        amendment_gaps,
        keywords=("amendment", "mandatory", "missing field", "incomplete"),
    ),
    Tool(
        "amendment_changes",
        "both",
        "Every amendment and the terms it changed (fee, threshold, stores, dates), and which are still in force",
        {"agreement_id": "optional, e.g. A029"},
        amendment_changes,
        keywords=("amended", "amendments", "what changed", "changed terms", "revised"),
    ),
    Tool(
        "data_quality",
        "inspect",
        "Data-quality issues per file, their impact, and the gate",
        {"file": "visits.csv"},
        data_quality,
        keywords=(
            "data quality",
            "quality",
            "quarantine",
            "bad data",
            "issues",
            "gate",
            "wrong data",
            "contradict",
        ),
    ),
    Tool(
        "model_cost",
        "inspect",
        "Model calls and cost of the pipeline runs and of the chat",
        {},
        model_cost,
        keywords=("cost", "spend", "price", "token", "budget"),
    ),
    Tool(
        "match_routing",
        "both",
        "Agentic matching: for one deduction or all, what literal, normalized and fuzzy read, how sure, and which lines need the model",
        {"deduction_id": "optional deduction id"},
        match_routing,
        keywords=(
            "routing",
            "agentic",
            "confidence",
            "needs the model",
            "need the model",
            "sent to the model",
            "how was it matched",
            "how is it matched",
            "which lines",
            "unsure lines",
        ),
    ),
    Tool(
        "standardization_report",
        "both",
        "How raw silo exports (ERP, finance, field app, DMS) were mapped and converted to the standard tables",
        {},
        standardization_report,
        keywords=(
            "standardiz",
            "standardis",
            "raw data",
            "raw export",
            "silo",
            "ingest",
            "field mapping",
            "mapped",
            "daily to weekly",
            "daily sales",
        ),
    ),
    Tool(
        "method_examples",
        "both",
        "Why literal, normalized, fuzzy and the model fail, with real example lines",
        {
            "method": "optional: literal, normalized, fuzzy_basic, fuzzy, agentic or model"
        },
        method_examples,
        keywords=(
            "method fail",
            "methods fail",
            "literal fail",
            "normalized fail",
            "fuzzy fail",
            "model fail",
            "llm fail",
            "why literal",
            "why normalized",
            "why fuzzy",
            "failure examples",
            "where literal",
            "where fuzzy",
        ),
    ),
    Tool(
        "technique",
        "inspect",
        "Exact vs fuzzy vs normalized vs model matching, measured",
        {},
        technique,
        keywords=(
            "technique",
            "fuzzy",
            "exact",
            "which method",
            "best method",
            "matching method",
            "method is best",
            "best matching",
            "llm vs",
            "compare",
            "benchmark",
            "approach",
        ),
    ),
    Tool(
        "data_lineage",
        "inspect",
        "How every data file is connected and which block reads it",
        {},
        data_lineage,
        keywords=(
            "connected",
            "lineage",
            "data used",
            "data aligned",
            "aligned",
            "pipeline",
            "blocks",
            "all the data",
        ),
    ),
    Tool(
        "sales_role",
        "inspect",
        "How weekly sales are used in dispute management",
        {},
        sales_role,
        keywords=(
            "weekly sales",
            "sales data",
            "sales used",
            "role of sales",
            "sales playing",
        ),
    ),
    Tool(
        "why_agentic",
        "inspect",
        "Where the solution is agentic and why not plain Python/ML",
        {},
        why_agentic,
        keywords=("agent", "agentic", "why python", "why not", "ml instead"),
    ),
    Tool(
        "security",
        "inspect",
        "Security policies and guardrails",
        {},
        security,
        keywords=("security", "guardrail", "policy", "policies", "safe"),
    ),
    Tool(
        "ai_metrics",
        "inspect",
        "Latency, tokens, cost and cache rate of the chat",
        {},
        ai_metrics,
        keywords=(
            "latency",
            "metrics",
            "performance",
            "observability",
            "dashboard",
            "cpu",
        ),
    ),
    Tool(
        "store_coverage",
        "both",
        "Shops in stores.csv that no agreement covers (after amendments), and shop ids in the data that stores.csv does not know",
        {"retailer_id": "optional, e.g. R03; omit for all retailers"},
        store_coverage,
        keywords=(
            "no agreement",
            "no agreements",
            "any agreement",
            "any agreements",
            "without agreement",
            "without an agreement",
            "without a deal",
            "no deal",
            "not covered",
            "uncovered",
            "coverage",
            "not in stores",
            "unknown store",
        ),
        examples=("what are the stores which don't have any agreements?",),
    ),
    Tool(
        "query_data",
        "both",
        "One read-only SQL SELECT (sqlite) over the data when no other tool fits; at most 200 rows. Tables: SCHEMA",
        {"sql": "SELECT ..."},
        query_data,
    ),
]

BY_NAME = {tool.name: tool for tool in REGISTRY}


def catalog(mode: str, data: Data | None = None) -> str:
    return "\n".join(
        tool.line().replace("SCHEMA", schema_text(data))
        for tool in REGISTRY
        if tool.allowed(mode)
    )


def kinds() -> dict[str, tuple[str, str]]:
    return KINDS
