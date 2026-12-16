"""Raw silos: the same data as data/out, written the way each team's system exports it.

The solution reads one standard folder (data/SCHEMA.md). A real company does not
have one: the ERP, finance, the field app and the distributors' DMS each export
their own files, with their own column names, date styles, money formats, Yes/No
flags and grain (daily bills, not weekly sales). This writes those exports from a
finished standard folder, so the ingest pipeline (shelfguard/ingest.py) can be shown
turning them back into the standard and checked against where they came from.

  erp/customer_master.csv        Cust Code, Customer Name                 -> retailers
  erp/outlet_master.csv          Outlet Code, Cust Code, Zone, Beat Cluster -> stores
  erp/material_master.csv        Material, Brand Name, Product Category, MRP (Rs) -> products
  finance/claims_export.csv      Claim No, Debit Note No, Claim Date (dd/mm/yyyy),
                                 Claim Period (Nov-2025), Claim Amount (Rs 64,104.00),
                                 Outlets (comma list), Narration         -> deductions
  field_app/visit_log.csv        Visited On (01-Nov-2025 10:32), Display Put Up? (Yes/No),
                                 Shelf Share (52.9%), Promo Price Seen (Y/N),
                                 Stock Status (OOS/Available)            -> visits
  dms/secondary_sales_daily.csv  Bill Date, Qty, Rate, Net Value: one row a day,
                                 for the latest weeks                    -> sales (weekly)
  dms/sales_weekly_archive.csv   the older weeks, already weekly         -> sales
  agreements/*.md, meta.json     copied as they are

Each file also carries columns the solution does not use (GSTIN, Created By), as
real exports do. Nothing under _key/ is read or copied.

  python data/silos.py --src data/out --out data/silos --daily-weeks 8
"""

from __future__ import annotations

import argparse
import csv
import random
import shutil
from collections.abc import Iterable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

MONTHS = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _write(path: Path, header: list[str], rows: Iterable[list[Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        for row in rows:
            writer.writerow(row)
            count += 1
    return count


def _day(text: str) -> date:
    return date.fromisoformat(text[:10])


def _inr(amount: str) -> str:
    """64104 -> 'Rs 64,104.00' in the Indian grouping a finance export uses."""

    value = float(amount)
    whole, paise = f"{value:.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "Rs " + ",".join([*groups, tail]) + f".{paise}"


def _flag(value: str, yes: str, no: str) -> str:
    """A checkbox as the app writes it. An empty box stays empty: not known is not No."""

    text = value.strip().lower()
    return yes if text == "true" else no if text == "false" else ""


def make_silos(
    src: Path, out: Path, *, daily_weeks: int = 8, seed: int = 11
) -> dict[str, int]:
    """Write the raw exports of src (a standard folder) to out. Returns rows per file."""

    if not (src / "deductions.csv").exists():
        raise FileNotFoundError(f"{src} has no deductions.csv")
    if out.resolve() == src.resolve():
        raise ValueError("--out must be a new folder, not the source")
    if out.exists():
        shutil.rmtree(out)
    rng = random.Random(seed)
    written: dict[str, int] = {}

    retailers = _rows(src / "retailers.csv")
    written["erp/customer_master.csv"] = _write(
        out / "erp" / "customer_master.csv",
        ["Cust Code", "Customer Name", "GSTIN", "Created By"],
        (
            [r["retailer_id"], r["name"], f"27AAAC{i:04d}Z1", "erp_admin"]
            for i, r in enumerate(retailers)
        ),
    )
    stores = _rows(src / "stores.csv")
    written["erp/outlet_master.csv"] = _write(
        out / "erp" / "outlet_master.csv",
        ["Outlet Code", "Cust Code", "Zone", "Beat Cluster", "Pin Code"],
        (
            [s["store_id"], s["retailer_id"], s["region"], s["cluster"], 400000 + i]
            for i, s in enumerate(stores)
        ),
    )
    products = _rows(src / "products.csv")
    written["erp/material_master.csv"] = _write(
        out / "erp" / "material_master.csv",
        ["Material", "Brand Name", "Product Category", "MRP (Rs)", "HSN"],
        (
            [
                p["product_id"],
                p["brand"],
                p["category"],
                f"₹{float(p['list_price']):.2f}",
                "2202",
            ]
            for p in products
        ),
    )

    def period(start: str, end: str) -> str:
        first, last = _day(start), _day(end)
        if (
            first.day == 1
            and (last + timedelta(days=1)).day == 1
            and first.month == last.month
        ):
            return f"{MONTHS[first.month - 1]}-{first.year}"
        return f"{first:%d/%m/%Y} - {last:%d/%m/%Y}"

    deductions = _rows(src / "deductions.csv")
    written["finance/claims_export.csv"] = _write(
        out / "finance" / "claims_export.csv",
        [
            "Claim No",
            "Customer Code",
            "Debit Note No",
            "Claim Date",
            "Claim Period",
            "Claim Amount",
            "Outlets",
            "Narration",
            "Posted By",
        ],
        (
            [
                d["deduction_id"],
                d["retailer_id"],
                d["invoice_id"],
                f"{_day(d['date']):%d/%m/%Y}",
                period(d["period_start"], d["period_end"]),
                _inr(d["amount"]),
                ", ".join(d["stores_cited"].split("|")),
                d["reference_text"],
                "AR team",
            ]
            for d in deductions
        ),
    )

    visits = _rows(src / "visits.csv")

    def visited_on(text: str) -> str:
        day = _day(text)
        return f"{day.day:02d}-{MONTHS[day.month - 1]}-{day.year} {rng.randint(9, 18):02d}:{rng.randint(0, 59):02d}"

    written["field_app/visit_log.csv"] = _write(
        out / "field_app" / "visit_log.csv",
        [
            "Visit Ref",
            "Outlet",
            "Visited On",
            "Display Put Up?",
            "Shelf Share",
            "Promo Price Seen",
            "Stock Status",
            "Remarks",
            "App Version",
        ],
        (
            [
                v["visit_id"],
                v["store_id"],
                visited_on(v["date"]),
                _flag(v["display_present"], "Yes", "No"),
                f"{v['shelf_share_pct']}%" if v["shelf_share_pct"] else "",
                _flag(v["promo_price_seen"], "Y", "N"),
                _flag(v["out_of_stock"], "OOS", "Available"),
                v["rep_notes"],
                "4.2.1",
            ]
            for v in visits
        ),
    )

    # Sales: the latest weeks as daily bills, the older ones as a weekly archive.
    with (src / "sales_weekly.csv").open(newline="", encoding="utf-8") as handle:
        weeks = sorted({row["week"] for row in csv.DictReader(handle)})
    recent = set(weeks[-daily_weeks:]) if daily_weeks > 0 else set()

    def daily() -> Iterable[list[Any]]:
        with (src / "sales_weekly.csv").open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                if row["week"] not in recent:
                    continue
                start = _day(row["week"])
                units = int(float(row["units"]))
                price = float(row["price"])
                split = [0] * 7
                for _ in range(units):
                    split[rng.randrange(7)] += 1
                for offset, qty in enumerate(split):
                    if qty == 0 and offset:
                        continue  # a day with no bill writes no line (day 1 always does)
                    yield [
                        f"{start + timedelta(days=offset):%d/%m/%Y}",
                        row["store_id"],
                        row["product_id"],
                        qty,
                        f"{price:.2f}",
                        f"{qty * price:.2f}",
                    ]

    def archive() -> Iterable[list[Any]]:
        with (src / "sales_weekly.csv").open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                if row["week"] in recent:
                    continue
                yield [
                    row["week"],
                    row["store_id"],
                    row["product_id"],
                    row["units"],
                    row["price"],
                ]

    written["dms/secondary_sales_daily.csv"] = _write(
        out / "dms" / "secondary_sales_daily.csv",
        ["Bill Date", "Outlet Code", "SKU Code", "Qty", "Rate", "Net Value"],
        daily(),
    )
    written["dms/sales_weekly_archive.csv"] = _write(
        out / "dms" / "sales_weekly_archive.csv",
        ["Week Starting", "Outlet", "Material Code", "Units Sold", "Avg Selling Price"],
        archive(),
    )

    if (src / "agreements").exists():
        shutil.copytree(src / "agreements", out / "agreements")
        written["agreements"] = len(list((out / "agreements").glob("*.md")))
    if (src / "meta.json").exists():
        shutil.copy2(src / "meta.json", out / "meta.json")
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--src", type=Path, default=Path("data/out"))
    parser.add_argument("--out", type=Path, default=Path("data/silos"))
    parser.add_argument("--daily-weeks", type=int, default=8)
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args(argv)
    for name, count in make_silos(
        args.src, args.out, daily_weeks=args.daily_weeks, seed=args.seed
    ).items():
        print(f"{count:>8}  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
