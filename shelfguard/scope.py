"""The master filter: which retailers and which months a page, a question or a run covers.

A scope is a set of retailer ids (empty means every retailer) and a span of calendar
months, first and last inclusive (empty means open-ended). Every finding rule of the
statement depends only on lines of the same retailer and the same month: an agreement
and its stores belong to one retailer, a duplicate repeats the same agreements in the
same period, and compliance counts the visits of that month. So a slice by retailer
and month decides every line in it exactly as the whole data would. That is what makes
it safe to run the pipeline, or ask the model, on the slice alone.

`Buckets` indexes rows by retailer and month once, so a slice of a large ledger (1,000
retailers by 60 months) reads only the buckets it needs instead of every row.
"""

from __future__ import annotations

import csv
import json
import re
import shutil
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Generic, TypeVar

from shelfguard.standardize import parse_date

MAX_RETAILERS = 5000
_RETAILER = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")
_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
_ISO = re.compile(r"^\d{4}-\d{2}")


def month_of(value: object) -> str:
    """ "2026-03-01" -> "2026-03"; other ways of writing a date are read too; "" when unreadable."""

    if isinstance(value, date):
        return value.strftime("%Y-%m")
    text = str(value or "").strip()
    if _ISO.match(text):
        return text[:7]
    found = parse_date(text) if text else None
    return found.strftime("%Y-%m") if found else ""


@dataclass(frozen=True)
class Scope:
    retailers: frozenset[str] = frozenset()
    start: str = ""  # first month, "YYYY-MM", inclusive; "" = from the beginning
    end: str = ""  # last month, inclusive; "" = to the latest

    @property
    def everything(self) -> bool:
        return not self.retailers and not self.start and not self.end

    def has_retailer(self, retailer_id: str) -> bool:
        return not self.retailers or retailer_id in self.retailers

    def has_month(self, month: str) -> bool:
        """A month inside the span. An unreadable month is kept only by an open span."""

        if not self.start and not self.end:
            return True
        if not month:
            return False
        return (not self.start or month >= self.start) and (
            not self.end or month <= self.end
        )

    def contains(self, retailer_id: str, month: str) -> bool:
        return self.has_retailer(retailer_id) and self.has_month(month)

    def overlaps(self, first: date | str, last: date | str) -> bool:
        """A date range (an agreement's dates) with at least one month in the span."""

        lo, hi = month_of(first), month_of(last)
        if self.end and lo and lo > self.end:
            return False
        return not (self.start and hi and hi < self.start)

    def key(self) -> str:
        """A stable text for caches, run fingerprints and the model's context."""

        if self.everything:
            return "all"
        return f"r={','.join(sorted(self.retailers)) or '*'};m={self.start or '*'}..{self.end or '*'}"

    def as_dict(self) -> dict[str, Any]:
        return {"retailers": sorted(self.retailers), "from": self.start, "to": self.end}

    def describe(self, names: Mapping[str, str] | None = None) -> str:
        """In words: "MoreMart (R01) and FreshBasket (R02), 2026-01 to 2026-06"."""

        if self.everything:
            return "every retailer, every month"
        names = names or {}
        ids = sorted(self.retailers)
        if not ids:
            who = "every retailer"
        elif len(ids) <= 3:
            who = ", ".join(
                f"{names.get(i) or i} ({i})" if names.get(i) else i for i in ids
            )
        else:
            who = f"{len(ids)} retailers"
        if self.start and self.end:
            when = (
                self.start if self.start == self.end else f"{self.start} to {self.end}"
            )
        elif self.start:
            when = f"from {self.start}"
        elif self.end:
            when = f"up to {self.end}"
        else:
            when = "every month"
        return f"{who}, {when}"


EVERYTHING = Scope()


def make_scope(
    retailers: Iterable[str] | str | None = None,
    start: str | None = "",
    end: str | None = "",
) -> Scope:
    """A checked scope. Raises ValueError with a message a person can act on."""

    if isinstance(retailers, str):
        retailers = retailers.split(",")
    ids = frozenset(item.strip() for item in (retailers or []) if item and item.strip())
    if len(ids) > MAX_RETAILERS:
        raise ValueError(f"pick at most {MAX_RETAILERS} retailers")
    bad = sorted(item for item in ids if not _RETAILER.match(item))
    if bad:
        raise ValueError(f"not a retailer id: {bad[0][:40]}")
    first, last = (start or "").strip(), (end or "").strip()
    for label, value in (("from", first), ("to", last)):
        if value and not _MONTH.match(value):
            raise ValueError(
                f"'{label}' must be a month written YYYY-MM, not {value[:20]}"
            )
    if first and last and first > last:
        raise ValueError(f"the first month ({first}) is after the last ({last})")
    return Scope(ids, first, last)


def from_query(query: Mapping[str, list[str]]) -> Scope:
    """retailers=R01,R02&from=2026-01&to=2026-06 (each optional)."""

    def one(name: str) -> str:
        return (query.get(name) or [""])[0]

    return make_scope(one("retailers"), one("from"), one("to"))


def from_payload(payload: object) -> Scope:
    """{"retailers": [...], "from": "2026-01", "to": "2026-06"}; anything else is everything."""

    if not isinstance(payload, Mapping):
        return EVERYTHING
    retailers = payload.get("retailers") or []
    if not isinstance(retailers, list | tuple | str):
        raise ValueError("retailers must be a list of ids")
    return make_scope(
        retailers, str(payload.get("from") or ""), str(payload.get("to") or "")
    )


T = TypeVar("T")


class Buckets(Generic[T]):
    """Rows indexed by (retailer, month), keeping their order.

    A slice reads the buckets of the chosen retailers and months only, so it costs
    what the slice holds, not what the ledger holds.
    """

    def __init__(
        self,
        rows: list[T],
        retailer_of: Callable[[T], str],
        month_of_row: Callable[[T], str],
    ) -> None:
        self.rows = rows
        self._by: dict[str, dict[str, list[int]]] = {}
        for index, row in enumerate(rows):
            self._by.setdefault(retailer_of(row), {}).setdefault(
                month_of_row(row), []
            ).append(index)

    def select(self, scope: Scope) -> list[T]:
        if scope.everything:
            return self.rows
        chosen: list[int] = []
        retailers = (
            [r for r in scope.retailers if r in self._by]
            if scope.retailers
            else list(self._by)
        )
        for retailer in retailers:
            for month, positions in self._by[retailer].items():
                if scope.has_month(month):
                    chosen.extend(positions)
        chosen.sort()
        return [self.rows[index] for index in chosen]

    def facets(self) -> tuple[dict[str, int], list[str]]:
        """Lines per retailer, and every month that has a line, in order."""

        per = {
            retailer: sum(len(positions) for positions in months.values())
            for retailer, months in self._by.items()
        }
        months = sorted({m for months in self._by.values() for m in months if m})
        return per, months


# ---------- a run on the slice ----------


def _read(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def _write(path: Path, fields: list[str], rows: Iterable[dict[str, str]]) -> int:
    count = 0
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
            count += 1
    return count


def _agreement_retailer(
    text: str, retailer_ids: set[str], store_retailer: Mapping[str, str]
) -> str:
    """The retailer an agreement text states: its "retailer_id:" term, else the one known
    retailer id it names, else the retailer of the stores it lists; "" when unclear."""

    term = re.search(r"retailer_id\s*[:=]\s*([A-Za-z0-9_.-]+)", text)
    if term and term.group(1) in retailer_ids:
        return term.group(1)
    named = retailer_ids & set(re.findall(r"[A-Za-z0-9_]+", text))
    if len(named) == 1:
        return next(iter(named))
    owners = {
        store_retailer[s]
        for s in re.findall(r"[A-Za-z0-9_]+", text)
        if s in store_retailer
    }
    return next(iter(owners)) if len(owners) == 1 else ""


def slice_folder(source: Path, target: Path, scope: Scope) -> dict[str, int]:
    """Copy the part of a data folder the scope covers into `target`, for a run on it.

    Deductions: the scope's retailers and months. Stores and retailers: the scope's
    retailers. Visits: their stores, in the scope's months. Sales: their stores (the
    lift's baseline weeks come before the deal, so weeks are not cut). Agreements: those
    of the scope's retailers, with their amendments, and any file whose retailer cannot
    be read (the data-quality check reports it). Products and field executives whole.
    The answer key is never copied. Returns the rows written per file.
    """

    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    counts: dict[str, int] = {}

    stores_path = source / "stores.csv"
    store_retailer: dict[str, str] = {}
    if stores_path.exists():
        fields, rows = _read(stores_path)
        store_retailer = {r.get("store_id", ""): r.get("retailer_id", "") for r in rows}
        counts["stores.csv"] = _write(
            target / "stores.csv",
            fields,
            (r for r in rows if scope.has_retailer(r.get("retailer_id", ""))),
        )
    kept_stores = {s for s, r in store_retailer.items() if scope.has_retailer(r)}

    retailer_ids = set(store_retailer.values())
    retailers_path = source / "retailers.csv"
    if retailers_path.exists():
        fields, rows = _read(retailers_path)
        retailer_ids |= {r.get("retailer_id", "") for r in rows}
        counts["retailers.csv"] = _write(
            target / "retailers.csv",
            fields,
            (r for r in rows if scope.has_retailer(r.get("retailer_id", ""))),
        )

    fields, rows = _read(source / "deductions.csv")
    counts["deductions.csv"] = _write(
        target / "deductions.csv",
        fields,
        (
            r
            for r in rows
            if scope.contains(r.get("retailer_id", ""), month_of(r.get("period_start")))
        ),
    )

    visits_path = source / "visits.csv"
    if visits_path.exists():
        fields, rows = _read(visits_path)
        counts["visits.csv"] = _write(
            target / "visits.csv",
            fields,
            (
                r
                for r in rows
                if r.get("store_id", "") in kept_stores
                # An unreadable date stays, so the data-quality check still reports it.
                and (
                    scope.has_month(month_of(r.get("date")))
                    or not month_of(r.get("date"))
                )
            ),
        )

    sales_path = source / "sales_weekly.csv"
    if sales_path.exists():
        if scope.retailers:
            fields, rows = _read(sales_path)
            counts["sales_weekly.csv"] = _write(
                target / "sales_weekly.csv",
                fields,
                (r for r in rows if r.get("store_id", "") in kept_stores),
            )
        else:
            shutil.copy2(sales_path, target / "sales_weekly.csv")

    for name in ("products.csv", "field_executives.csv"):
        if (source / name).exists():
            shutil.copy2(source / name, target / name)

    folder = source / "agreements"
    if folder.is_dir():
        (target / "agreements").mkdir()
        bases = {p.stem: p for p in folder.glob("*.md") if "_amend_" not in p.stem}
        keep: set[str] = set()
        for stem, path in bases.items():
            retailer = _agreement_retailer(
                path.read_text(encoding="utf-8"),
                retailer_ids,
                store_retailer,
            )
            if not retailer or scope.has_retailer(retailer):
                keep.add(stem)
        written = 0
        for path in sorted(folder.glob("*.md")):
            base = path.stem.split("_amend_")[0]
            if base in keep or base not in bases:
                shutil.copy2(path, target / "agreements" / path.name)
                written += 1
        counts["agreements"] = written

    meta_path = source / "meta.json"
    meta: dict[str, Any] = (
        json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    )
    meta["scope"] = scope.as_dict()
    meta["sliced_from"] = str(source)
    (target / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return counts


def merge_results(
    previous: Path | None, scoped: Path, out: Path, scoped_ids: set[str]
) -> dict[str, int]:
    """The full ledger after a run on a slice: the slice's lines from the new run, every
    other line kept from the previous results. Without previous results the file holds
    the slice alone."""

    new = json.loads(scoped.read_text(encoding="utf-8"))
    new_rows = new.get("records", {}).get("deductions", [])
    kept: list[dict[str, Any]] = []
    if previous is not None and previous.exists():
        old = json.loads(previous.read_text(encoding="utf-8"))
        kept = [
            row
            for row in old.get("records", {}).get("deductions", [])
            if row.get("deduction_id") not in scoped_ids
        ]
    rows = sorted(kept + new_rows, key=lambda row: str(row.get("deduction_id", "")))
    new.setdefault("records", {})["deductions"] = rows
    out.write_text(json.dumps(new, indent=2, default=str), encoding="utf-8")
    return {"rerun": len(new_rows), "kept": len(kept), "total": len(rows)}
