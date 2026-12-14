"""build_kpis: weekly sales of the promoted products, in the promoted shops.

Two tables: the units sold during each promotion (kpi.promotion_sales) and, per
deal and month, the units against the weekly baseline before the deal started
(kpi.sales_lift). The lift never decides a finding; check_proof shows it next
to the visits, and flags a month where the till and the visits disagree.
"""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel

from contract.block import Block, BlockContext, BlockResult, NoSettings


class BuildKpisInput(BaseModel):
    """No inputs."""


class BuildKpisOutput(BaseModel):
    rows: int
    units: int
    lift_rows: int = 0
    skipped_sales_rows: int = 0
    summary: str


def _as_date(value: object) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(str(value)[:10])


class _Window(BaseModel):
    agreement_id: str
    start: dt.date
    end: dt.date
    stores: set[str]
    products: set[str]


class BuildKpis(Block[BuildKpisInput, BuildKpisOutput]):
    name = "build_kpis"
    input_model = BuildKpisInput
    output_model = BuildKpisOutput
    settings_model = NoSettings

    def run(
        self, inputs: BuildKpisInput, ctx: BlockContext
    ) -> BlockResult[BuildKpisOutput]:
        agreements = [
            _Window(
                agreement_id=str(row["agreement_id"]),
                start=_as_date(row["start_date"]),
                end=_as_date(row["end_date"]),
                stores=set(str(row["stores"] or "").split("|")) - {""},
                products=set(str(row["products"] or "").split("|")) - {""},
            )
            for row in ctx.store.query(
                "SELECT agreement_id, start_date, end_date, stores, products "
                "FROM clean.agreements"
            )
        ]
        known_stores = (
            {
                str(row["store_id"])
                for row in ctx.store.query("SELECT store_id FROM raw.stores")
            }
            if "raw.stores" in ctx.store.tables()
            else set()
        )
        totals: dict[str, int] = {}
        in_month: dict[tuple[str, str], int] = {}
        weeks_in_month: dict[tuple[str, str], set[dt.date]] = {}
        baseline: dict[str, int] = {}
        baseline_weeks: dict[str, set[dt.date]] = {}
        store_month: dict[tuple[str, str, str], int] = {}
        store_weeks: dict[tuple[str, str, str], set[dt.date]] = {}
        store_base: dict[tuple[str, str], int] = {}
        store_base_weeks: dict[tuple[str, str], set[dt.date]] = {}
        skipped = 0
        for sale in ctx.store.query(
            "SELECT week, store_id, product_id, units FROM raw.sales_weekly"
        ):
            week = _as_date(sale["week"])
            store_id = str(sale["store_id"])
            product_id = str(sale["product_id"])
            units = int(sale["units"])
            if units < 0 or (known_stores and store_id not in known_stores):
                skipped += 1
                continue
            for agreement in agreements:
                if (
                    store_id not in agreement.stores
                    or product_id not in agreement.products
                ):
                    continue
                if agreement.start <= week <= agreement.end:
                    totals[agreement.agreement_id] = (
                        totals.get(agreement.agreement_id, 0) + units
                    )
                    key = (agreement.agreement_id, week.strftime("%Y-%m"))
                    in_month[key] = in_month.get(key, 0) + units
                    weeks_in_month.setdefault(key, set()).add(week)
                    skey = (agreement.agreement_id, store_id, key[1])
                    store_month[skey] = store_month.get(skey, 0) + units
                    store_weeks.setdefault(skey, set()).add(week)
                elif agreement.start - dt.timedelta(weeks=8) <= week < agreement.start:
                    baseline[agreement.agreement_id] = (
                        baseline.get(agreement.agreement_id, 0) + units
                    )
                    baseline_weeks.setdefault(agreement.agreement_id, set()).add(week)
                    bkey = (agreement.agreement_id, store_id)
                    store_base[bkey] = store_base.get(bkey, 0) + units
                    store_base_weeks.setdefault(bkey, set()).add(week)
        lift_rows = []
        for (agreement_id, month), units in sorted(in_month.items()):
            weeks = len(weeks_in_month[(agreement_id, month)])
            base_weeks = len(baseline_weeks.get(agreement_id, set()))
            per_week = units / weeks if weeks else 0.0
            base = baseline.get(agreement_id, 0) / base_weeks if base_weeks else 0.0
            lift_rows.append(
                {
                    "agreement_id": agreement_id,
                    "month": month,
                    "units": units,
                    "units_per_week": round(per_week, 1),
                    "baseline_per_week": round(base, 1),
                    "lift_pct": round(100 * (per_week - base) / base, 1)
                    if base
                    else None,
                }
            )
        if lift_rows:
            ctx.store.write("kpi.sales_lift", lift_rows)
        store_rows = []
        for (agreement_id, store_id, month), units in sorted(store_month.items()):
            weeks = len(store_weeks[(agreement_id, store_id, month)])
            base_weeks = len(store_base_weeks.get((agreement_id, store_id), set()))
            per_week = units / weeks if weeks else 0.0
            base = (
                store_base.get((agreement_id, store_id), 0) / base_weeks
                if base_weeks
                else 0.0
            )
            store_rows.append(
                {
                    "agreement_id": agreement_id,
                    "store_id": store_id,
                    "month": month,
                    "units_per_week": round(per_week, 1),
                    "baseline_per_week": round(base, 1),
                    "lift_pct": round(100 * (per_week - base) / base, 1)
                    if base
                    else None,
                }
            )
        if store_rows:
            ctx.store.write("kpi.store_sales_lift", store_rows)
        if skipped:
            ctx.note(
                f"skipped {skipped} sales rows with negative units or unknown shops"
            )
        rows = [
            {"agreement_id": agreement_id, "units": units}
            for agreement_id, units in sorted(totals.items())
        ]
        if rows:
            ctx.store.write("kpi.promotion_sales", rows)
        units = sum(totals.values())
        ctx.note(f"promotion sales: {units} units across {len(rows)} agreements")
        return ctx.result(
            BuildKpisOutput(
                rows=len(rows),
                units=units,
                lift_rows=len(lift_rows),
                skipped_sales_rows=skipped,
                summary=f"{units} units sold during the promotions; lift for {len(lift_rows)} deal-months",
            )
        )
