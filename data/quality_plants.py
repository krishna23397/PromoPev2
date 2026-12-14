"""Plant wrong and contradictory data on top of a generated folder.

Runs after the tables and the answer key are written and before the generator's
self-check, so a plant that would change a scored finding fails the build. Each
plant is recorded in `_key/quality_key.json`; the system never reads that file.
"""

from __future__ import annotations

import csv
import json
import random
import re
from datetime import date
from pathlib import Path
from typing import Any

from shelfguard.agreements import load_agreements


def _rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def _write(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _next_agreement_id(folder: Path, used: set[str]) -> str:
    numbers = [
        int(path.stem[1:4])
        for path in folder.glob("A*.md")
        if re.fullmatch(r"A\d{3}", path.stem)
    ]
    candidate = max(numbers, default=0) + 1
    while f"A{candidate:03d}" in used:
        candidate += 1
    used.add(f"A{candidate:03d}")
    return f"A{candidate:03d}"


def _deal(
    agreement_id: str,
    retailer_id: str,
    stores: list[str],
    *,
    start: str = "2025-01-01",
    end: str = "2025-03-31",
    fee: str | None = "50000",
    threshold: str | None = "80",
    promo: str,
) -> str:
    lines = [
        f"# Promotion agreement {agreement_id}",
        "",
        f"{agreement_id} with {retailer_id}, promo code {promo}, mechanic display, "
        f"from {start} to {end}.",
        "",
        "## Terms",
        f"- agreement_id: {agreement_id}",
        f"- retailer_id: {retailer_id}",
        f"- promo_code: {promo}",
        "- mechanic: display",
        f"- start_date: {start}",
        f"- end_date: {end}",
    ]
    if fee is not None:
        lines.append(f"- monthly_fee_inr: {fee}")
    if threshold is not None:
        lines.append(f"- compliance_threshold_pct: {threshold}")
    lines.append(f"- stores: {'|'.join(stores)}")
    return "\n".join(lines) + "\n"


def plant(out: Path, settings: dict[str, Any], seed: int, as_of: str) -> list[dict]:
    """Apply the plants named in settings. Returns what was planted."""

    if not settings.get("enabled", True):
        return []
    rng = random.Random(seed * 7919 + 17)
    planted: list[dict] = []
    folder = out / "agreements"
    _sf, stores = _rows(out / "stores.csv")
    by_retailer: dict[str, list[str]] = {}
    for row in stores:
        by_retailer.setdefault(row["retailer_id"], []).append(row["store_id"])
    retailers = sorted(by_retailer)
    _pf, products = _rows(out / "products.csv")
    product_ids = [row["product_id"] for row in products]
    agreements = load_agreements(folder, stores)
    used_ids = {agreement.agreement_id for agreement in agreements}

    def count(name: str) -> int:
        return int(settings.get(name, 0) or 0)

    # --- agreements: extra files, dated 2025 so no 2026 deduction can match them
    promo_serial = 9900
    for kind in (
        "agreement_missing_fields",
        "agreement_dates_reversed",
        "agreement_store_other_retailer",
    ):
        for _ in range(count(kind)):
            agreement_id = _next_agreement_id(folder, used_ids)
            promo_serial += 1
            retailer = rng.choice(retailers)
            shops = sorted(rng.sample(by_retailer[retailer], 3))
            if kind == "agreement_missing_fields":
                text = _deal(
                    agreement_id,
                    retailer,
                    shops,
                    fee=None,
                    threshold=None,
                    promo=f"PC-{promo_serial}",
                )
            elif kind == "agreement_dates_reversed":
                text = _deal(
                    agreement_id,
                    retailer,
                    shops,
                    start="2025-06-01",
                    end="2025-01-31",
                    promo=f"PC-{promo_serial}",
                )
            else:
                other = rng.choice([item for item in retailers if item != retailer])
                shops = sorted([*shops, by_retailer[other][0]])
                text = _deal(agreement_id, retailer, shops, promo=f"PC-{promo_serial}")
            (folder / f"{agreement_id}.md").write_text(text, encoding="utf-8")
            planted.append({"file": f"agreements/{agreement_id}.md", "kind": kind})

    # --- a real deal whose prose states another fee; the terms block is untouched
    bases = sorted(path for path in folder.glob("A*.md") if "_amend_" not in path.stem)
    real = [path for path in bases if path.stem in {a.agreement_id for a in agreements}]
    for path in rng.sample(real, min(count("agreement_prose_conflict"), len(real))):
        text = path.read_text(encoding="utf-8")
        prose, terms = text.split("## Terms", 1)
        fee = re.search(r"monthly fee INR\s*(\d+)", prose)
        if not fee:
            continue
        wrong = int(fee.group(1)) + 25000
        prose = prose.replace(fee.group(0), f"monthly fee INR {wrong}", 1)
        path.write_text(prose + "## Terms" + terms, encoding="utf-8")
        planted.append(
            {"file": f"agreements/{path.name}", "kind": "agreement_prose_conflict"}
        )

    # --- a real amendment loses the line naming its deal (applied by file name)
    amendments = sorted(folder.glob("A*_amend_*.md"))
    for path in rng.sample(
        amendments, min(count("amendment_missing_fields"), len(amendments))
    ):
        lines = [
            line
            for line in path.read_text(encoding="utf-8").splitlines()
            if not line.strip().lower().startswith("- agreement_id:")
        ]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        planted.append(
            {"file": f"agreements/{path.name}", "kind": "amendment_missing_fields"}
        )

    for _ in range(count("amendment_without_base")):
        ghost = _next_agreement_id(folder, used_ids)
        path = folder / f"{ghost}_amend_1.md"
        path.write_text(
            f"# Amendment 1 to {ghost}\n\n## Terms\n- agreement_id: {ghost}\n"
            "- amendment: 1\n- end_date: 2026-03-31\n",
            encoding="utf-8",
        )
        planted.append(
            {"file": f"agreements/{path.name}", "kind": "amendment_without_base"}
        )

    # --- visits
    vfields, visits = _rows(out / "visits.csv")
    serial = max(int(row["visit_id"][1:]) for row in visits) + 1
    shelf_stores = {
        store_id
        for agreement in agreements
        if agreement.mechanic == "shelf_placement"
        for store_id in agreement.stores
    }

    def new_visit(store_id: str, day: str, **extra: str) -> dict[str, str]:
        nonlocal serial
        row = {name: "" for name in vfields}
        row.update(
            {
                "visit_id": f"V{serial:06d}",
                "store_id": store_id,
                "date": day,
                "display_present": "true",
                "shelf_share_pct": "40",
                "promo_price_seen": "true",
                "out_of_stock": "false",
                "rep_notes": "Everything in place.",
            }
        )
        if "rep_id" in row and visits:
            row["rep_id"] = visits[0].get("rep_id", "")
        row.update(extra)
        serial += 1
        return row

    added: list[dict[str, str]] = []
    for index in range(count("visit_unknown_store")):
        row = new_visit(f"S{901 + index}", "2026-03-10")
        added.append(row)
        planted.append(
            {"file": "visits.csv", "kind": "visit_unknown_store", "id": row["visit_id"]}
        )
    after = date.fromisoformat(as_of)
    agreement_shops = sorted({s for agreement in agreements for s in agreement.stores})
    for index in range(count("visit_future_date")):
        day = date(after.year + 1, 1 + index % 12, 15).isoformat()
        row = new_visit(rng.choice(agreement_shops), day)
        added.append(row)
        planted.append(
            {"file": "visits.csv", "kind": "visit_future_date", "id": row["visit_id"]}
        )
    # Shelf share only decides shelf_placement deals, so a share above 100 on a
    # shop with no shelf deal changes no finding.
    candidates = [
        row
        for row in visits
        if row["store_id"] in agreement_shops and row["store_id"] not in shelf_stores
    ]
    for row in rng.sample(candidates, min(count("visit_bad_value"), len(candidates))):
        row["shelf_share_pct"] = str(100 + rng.randint(10, 60))
        planted.append(
            {"file": "visits.csv", "kind": "visit_bad_value", "id": row["visit_id"]}
        )
    covered = {s for agreement in agreements for s in agreement.stores}
    spare = sorted(row["store_id"] for row in stores if row["store_id"] not in covered)
    for row in rng.sample(visits, min(count("visit_duplicate_id"), len(visits))):
        if not spare:
            break
        copy = dict(row)
        copy["store_id"] = rng.choice(spare)
        added.append(copy)
        planted.append(
            {"file": "visits.csv", "kind": "visit_duplicate_id", "id": row["visit_id"]}
        )
    _write(out / "visits.csv", vfields, visits + added)

    # --- weekly sales (supporting evidence only)
    sfields, sales = _rows(out / "sales_weekly.csv")
    extra_sales: list[dict[str, str]] = []
    for index in range(count("sales_unknown_store")):
        extra_sales.append(
            {
                "week": "2026-03-02",
                "store_id": f"S{951 + index}",
                "product_id": product_ids[0],
                "units": "30",
                "price": "40",
            }
        )
        planted.append({"file": "sales_weekly.csv", "kind": "sales_unknown_store"})
    for index in range(count("sales_unknown_product")):
        extra_sales.append(
            {
                "week": "2026-03-02",
                "store_id": stores[0]["store_id"],
                "product_id": f"P{901 + index}",
                "units": "12",
                "price": "55",
            }
        )
        planted.append({"file": "sales_weekly.csv", "kind": "sales_unknown_product"})
    for row in rng.sample(sales, min(count("sales_bad_value"), len(sales))):
        row["units"] = str(-int(row["units"] or "1"))
        planted.append({"file": "sales_weekly.csv", "kind": "sales_bad_value"})
    # Cross-source contradiction: visits say a shop did not keep the deal that
    # month, the till says it sold well above its baseline. Sales never decide a
    # finding, so this only raises a signal for the analyst.
    wanted = count("sales_contradict_visits")
    if wanted:
        from collections import defaultdict as _dd

        from shelfguard.csvdata import load_visits
        from shelfguard.notes import store_complies

        visit_rows = load_visits(out / "visits.csv")
        grouped: dict[tuple[str, str], list] = _dd(list)
        for visit in visit_rows:
            grouped[(visit.store_id, visit.day.strftime("%Y-%m"))].append(visit)
        failing = []
        for agreement in agreements:
            for store_id in sorted(agreement.stores):
                for (store, month), rows in grouped.items():
                    if store != store_id or not (
                        agreement.start.strftime("%Y-%m")
                        <= month
                        <= agreement.end.strftime("%Y-%m")
                    ):
                        continue
                    if not store_complies(
                        rows, agreement.mechanic, agreement.shelf_share
                    ):
                        failing.append((agreement, store_id, month))
        for agreement, store_id, month in rng.sample(
            failing, min(wanted, len(failing))
        ):
            boosted = 0
            for row in sales:
                if (
                    row["store_id"] == store_id
                    and row["week"][:7] == month
                    and row["product_id"] in agreement.products
                    and int(row["units"]) > 0
                ):
                    row["units"] = str(int(int(row["units"]) * 1.7))
                    boosted += 1
            if boosted:
                planted.append(
                    {
                        "file": "sales_weekly.csv",
                        "kind": "sales_contradict_visits",
                        "id": f"{agreement.agreement_id}/{store_id}/{month}",
                    }
                )
    _write(out / "sales_weekly.csv", sfields, sales + extra_sales)

    key_dir = out / "_key"
    key_dir.mkdir(parents=True, exist_ok=True)
    (key_dir / "quality_key.json").write_text(
        json.dumps({"seed": seed, "plants": planted}, indent=2) + "\n", encoding="utf-8"
    )
    return planted
