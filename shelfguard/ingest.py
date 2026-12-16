"""Ingest raw silo exports and turn them into the standard data folder.

Data sits in silos: the ERP's masters, finance's claims export, the field app's
visit log, the distributors' daily bills. Each names its columns its own way and
writes dates, money, flags and lists its own way. This pipeline reads such a
folder, finds which standard table each file is and which column is which field,
converts every value to the standard (data/SCHEMA.md, as shelfguard/upload.py
checks it), rolls daily sales up to weeks, and says what it did and what it could
not read. The run then uses the standard folder as it uses any other.

Finding a field, cheapest first; the first that is sure wins:

  exact       the column is the field's own name (store_id, "Store ID")
  synonym     a name other systems use for it (Outlet Code, Claim No, MRP)
  similar     a close name, and the values look like the field's kind
              (dates for a date, amounts for money): similarity x value fit
  model       optional, only with approval: the fields still missing are put to the
              model with the column names and a few values; its answer is checked
              against the same value test before it is used

Converting a value, by the field's kind:

  date      ISO, 05/12/2025 (in the rules' date order), 01-Nov-2025 10:32, 1 Nov 2025
  money     Rs 64,104.00, ₹60, INR 1,23,456.50, 1.2 lakh: whole rupees stay an int,
            paise are kept to two places (int or float, never text)
  number    52.9%, 1,234 -> 52.9, 1234
  bool      a checkbox: Yes/No, Y/N, true/false, 1/0, OOS/Available -> true/false
  list      "S0005, S0036; S0058" -> S0005|S0036|S0058
  period    "Nov-2025", "11/2025", "01/11/2025 - 30/11/2025" -> period_start, period_end
  grain     a sales file with more than one weekday is daily: units are summed per
            Monday week, price is the units-weighted rate

It is enabled when needed (rules.yaml ingest.enabled): a folder that is already in
the standard does not go through it.

    python -m shelfguard.ingest --raw data/silos --out data/standardized
"""

from __future__ import annotations

import argparse
import csv
import difflib
import json
import re
import shutil
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from shelfguard.standardize import DEFAULT_DATE_ORDER, parse_date
from shelfguard.upload import COLUMNS

# The standard tables, with two kinds the upload check calls text: a list of ids,
# and a period that fills period_start and period_end when they are not given.
TABLES: dict[str, list[tuple[str, str]]] = {
    name: [
        (field_name, "list" if field_name == "stores_cited" else kind)
        for field_name, kind in columns
    ]
    for name, columns in COLUMNS.items()
}
TABLES["deductions.csv"] = [*TABLES["deductions.csv"], ("period", "period")]
# Fields a table cannot do without: without them a file is not that table.
KEYS = {
    "retailers.csv": ("retailer_id", "name"),
    "stores.csv": ("store_id", "retailer_id"),
    "products.csv": ("product_id",),
    "deductions.csv": ("deduction_id", "retailer_id", "amount"),
    "visits.csv": ("visit_id", "store_id", "date"),
    "sales_weekly.csv": ("week", "store_id", "product_id", "units"),
}
# Derived, never written: period becomes period_start and period_end.
VIRTUAL = {"period"}

# Other systems' names for each field: ERP, finance, field app and DMS exports.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "retailer_id": (
        "retailer code",
        "customer code",
        "cust code",
        "customer id",
        "chain code",
        "account code",
        "customer no",
        "party code",
    ),
    "name": (
        "retailer name",
        "customer name",
        "chain name",
        "account name",
        "party name",
    ),
    "store_id": (
        "store code",
        "outlet code",
        "outlet",
        "outlet id",
        "shop code",
        "store",
        "door code",
        "outlet no",
    ),
    "region": ("zone", "area", "territory", "state"),
    "cluster": ("beat", "beat cluster", "town class", "cluster name"),
    "product_id": (
        "sku",
        "sku code",
        "material",
        "material code",
        "item code",
        "article",
        "product code",
        "material no",
    ),
    "brand": ("brand name", "brand"),
    "category": ("product category", "segment", "category name"),
    "list_price": ("mrp", "mrp rs", "list price", "price list", "mrp inr"),
    "deduction_id": (
        "claim no",
        "claim id",
        "claim number",
        "deduction no",
        "deduction number",
        "claim ref",
    ),
    "invoice_id": (
        "invoice",
        "invoice no",
        "debit note no",
        "debit note",
        "dn no",
        "bill no",
        "invoice number",
    ),
    "period_start": ("from date", "start date", "period from"),
    "period_end": ("to date", "end date", "period to"),
    "period": ("claim period", "promo period", "month", "claim month"),
    "amount": (
        "claim amount",
        "deduction amount",
        "amt",
        "claim amt",
        "amount inr",
        "value",
    ),
    "stores_cited": ("outlets", "stores", "store list", "outlet list", "outlets cited"),
    "reference_text": (
        "reference",
        "narration",
        "description",
        "claim remarks",
        "ref text",
    ),
    "visit_id": ("visit ref", "visit no", "call id", "visit number", "call ref"),
    "display_present": (
        "display put up",
        "display",
        "display available",
        "display seen",
    ),
    "shelf_share_pct": ("shelf share", "share of shelf", "sos", "shelf share percent"),
    "promo_price_seen": (
        "promo price",
        "price tag",
        "promo price displayed",
        "offer price seen",
    ),
    "out_of_stock": ("oos", "stock status", "stock out", "stock availability"),
    "rep_notes": ("remarks", "comments", "notes", "rep remarks", "fse remarks"),
    "week": (
        "week starting",
        "week start",
        "week commencing",
        "bill date",
        "invoice date",
        "sale date",
    ),
    "units": ("qty", "quantity", "units sold", "sale qty", "pcs"),
    "price": (
        "rate",
        "avg selling price",
        "selling price",
        "asp",
        "unit price",
        "net rate",
    ),
}
# Words for a date field that name the table's own date (a visit date in a visit log).
SYNONYMS_BY_TABLE: dict[tuple[str, str], tuple[str, ...]] = {
    ("deductions.csv", "date"): (
        "claim date",
        "deduction date",
        "posting date",
        "document date",
    ),
    ("visits.csv", "date"): ("visited on", "visit date", "call date", "visit time"),
}

_TRUE = {
    "true",
    "t",
    "yes",
    "y",
    "1",
    "present",
    "done",
    "x",
    "✓",
    "oos",
    "out of stock",
    "stock out",
    "nil stock",
    "not available",
    "seen",
}
_FALSE = {
    "false",
    "f",
    "no",
    "n",
    "0",
    "absent",
    "available",
    "in stock",
    "ok",
    "not seen",
    "-",
}
_MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "jan",
            "feb",
            "mar",
            "apr",
            "may",
            "jun",
            "jul",
            "aug",
            "sep",
            "oct",
            "nov",
            "dec",
        ],
        1,
    )
}
_CURRENCY = re.compile(r"(?:₹|rs\.?|inr)", re.IGNORECASE)
_SCALE = {
    "lakh": 100_000,
    "lakhs": 100_000,
    "lac": 100_000,
    "crore": 10_000_000,
    "cr": 10_000_000,
    "k": 1_000,
}
_ID = re.compile(r"^[A-Za-z]{0,6}[-_]?[A-Za-z0-9-_]{1,20}$")


def _norm(name: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", name.lower()).split())


# ---------- values ----------


def parse_any_date(text: str, order: str = DEFAULT_DATE_ORDER) -> date | None:
    """A date written any of the ways exports write one, or None."""

    value = (text or "").strip()
    if not value:
        return None
    match = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", value)
    if match:
        try:
            return date(int(match[1]), int(match[2]), int(match[3]))
        except ValueError:
            return None
    match = re.match(r"^(\d{1,2})[\s/.-]+([A-Za-z]{3,9})[\s/.,-]+(\d{2,4})", value)
    if match and match[2][:3].lower() in _MONTHS:
        year = int(match[3]) + (2000 if len(match[3]) == 2 else 0)
        try:
            return date(year, _MONTHS[match[2][:3].lower()], int(match[1]))
        except ValueError:
            return None
    match = re.match(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})", value)
    if match:
        first, second = int(match[1]), int(match[2])
        year = int(match[3]) + (2000 if len(match[3]) == 2 else 0)
        day, month = (second, first) if order == "MDY" else (first, second)
        try:
            return date(year, month, day)
        except ValueError:
            return None
    return parse_date(value, order)


def parse_any_money(text: str) -> int | float | None:
    """Rupees as a number: whole rupees an int, paise kept to two places."""

    value = (text or "").strip()
    if not value:
        return None
    lowered = _CURRENCY.sub(" ", value.lower()).replace(",", "").strip()
    match = re.match(r"^(-?\d+(?:\.\d+)?)\s*([a-z]*)$", lowered)
    if not match:
        return None
    amount = float(match[1])
    if match[2]:
        if match[2] not in _SCALE:
            return None
        amount *= _SCALE[match[2]]
    amount = round(amount, 2)
    return int(amount) if amount.is_integer() else amount


def parse_number(text: str) -> int | float | None:
    """52.9%, 1,234, ₹60.00 -> 52.9, 1234, 60 (a price in a master is a number)."""

    value = _CURRENCY.sub("", (text or "").strip()).replace(",", "").rstrip("%").strip()
    try:
        number = float(value)
    except ValueError:
        return None
    return int(number) if number.is_integer() else round(number, 4)


def parse_bool(text: str) -> bool | None:
    value = " ".join((text or "").strip().lower().split())
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    return None


def parse_list(text: str) -> str:
    return "|".join(
        part.strip().upper()
        for part in re.split(r"[,;|/]+", text or "")
        if part.strip()
    )


def parse_period(
    text: str, order: str = DEFAULT_DATE_ORDER
) -> tuple[date, date] | None:
    """'Nov-2025', "Nov'25", '11/2025', '2025-11' or 'dd/mm/yyyy - dd/mm/yyyy'."""

    value = (text or "").strip()
    if not value:
        return None
    parts = re.split(r"\s+(?:-|to|–)\s+", value)
    if len(parts) == 2:
        first, last = parse_any_date(parts[0], order), parse_any_date(parts[1], order)
        if first and last:
            return first, last
    match = re.match(r"^([A-Za-z]{3,9})[\s'-]*(\d{2,4})$", value)
    if match and match[1][:3].lower() in _MONTHS:
        year = int(match[2]) + (2000 if len(match[2]) == 2 else 0)
        month = _MONTHS[match[1][:3].lower()]
    else:
        match = re.match(r"^(\d{1,2})[/-](\d{4})$", value) or None
        iso = re.match(r"^(\d{4})-(\d{1,2})$", value)
        if match:
            month, year = int(match[1]), int(match[2])
        elif iso:
            year, month = int(iso[1]), int(iso[2])
        else:
            return None
    if not 1 <= month <= 12:
        return None
    start = date(year, month, 1)
    end = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return start, end


def fits(values: Sequence[str], kind: str, order: str = DEFAULT_DATE_ORDER) -> float:
    """The share of non-empty sample values that read as this kind."""

    filled = [value for value in values if value and value.strip()]
    if not filled:
        return 0.5
    test: Callable[[str], bool]
    if kind == "date":
        test = lambda v: parse_any_date(v, order) is not None  # noqa: E731
    elif kind == "money":
        test = lambda v: parse_any_money(v) is not None  # noqa: E731
    elif kind == "number":
        test = lambda v: parse_number(v) is not None  # noqa: E731
    elif kind == "bool":
        test = lambda v: parse_bool(v) is not None  # noqa: E731
    elif kind == "period":
        test = lambda v: parse_period(v, order) is not None  # noqa: E731
    elif kind == "id":
        test = lambda v: bool(_ID.match(v.strip())) and parse_any_date(v, order) is None  # noqa: E731
    elif kind == "list":
        test = lambda v: all(_ID.match(p) for p in parse_list(v).split("|"))  # noqa: E731
    else:
        return 1.0
    return sum(1 for value in filled if test(value)) / len(filled)


# ---------- fields ----------


@dataclass
class Mapping:
    target: str
    source: str
    method: str  # exact | synonym | similar | model
    score: float
    sample_in: str = ""
    sample_out: str = ""


def _names(table: str, field_name: str) -> list[str]:
    own = [_norm(field_name.replace("_", " "))]
    return own + [
        _norm(item)
        for item in (
            *SYNONYMS.get(field_name, ()),
            *SYNONYMS_BY_TABLE.get((table, field_name), ()),
        )
    ]


# Short forms exports use, read as the words they stand for before names are compared.
_ABBREVIATIONS = {
    "dt": "date",
    "cd": "code",
    "no": "number",
    "num": "number",
    "nbr": "number",
    "amt": "amount",
    "qty": "quantity",
    "desc": "description",
    "disp": "display",
    "cust": "customer",
    "prod": "product",
    "mat": "material",
    "inv": "invoice",
    "ref": "reference",
    "pct": "percent",
    "perc": "percent",
    "wk": "week",
    "st": "store",
    "str": "store",
    "rtl": "retailer",
    "rmks": "remarks",
    "id": "code",
}
_FILLER = {"of", "the", "in", "on", "for", "a", "an", "rs", "inr"}


def _words(name: str) -> str:
    return " ".join(
        sorted(
            _ABBREVIATIONS.get(word, word)
            for word in name.split()
            if word not in _FILLER
        )
    )


def _similarity(header: str, names: Iterable[str]) -> float:
    header = _words(header)
    words = set(header.split())
    best = 0.0
    for name in names:
        name = _words(name)
        ratio = difflib.SequenceMatcher(None, header, name).ratio()
        other = set(name.split())
        jaccard = len(words & other) / len(words | other) if words | other else 0.0
        best = max(best, ratio, jaccard)
    return best


def map_fields(
    table: str,
    headers: Sequence[str],
    samples: dict[str, list[str]],
    *,
    min_similarity: float = 0.6,
    order: str = DEFAULT_DATE_ORDER,
) -> list[Mapping]:
    """Which column is which field: exact, then synonym, then similar. Greedy by score,
    one column per field."""

    candidates: list[tuple[float, int, str, str, str]] = []
    for rank, (field_name, kind) in enumerate(TABLES[table]):
        names = _names(table, field_name)
        for header in headers:
            normed = _norm(header)
            fit = fits(samples.get(header, []), kind, order)
            if normed == names[0]:
                method, score = "exact", 1.0
            elif normed in names[1:]:
                method, score = "synonym", 0.95
            else:
                method, score = (
                    "similar",
                    round(_similarity(normed, names) * (0.5 + fit / 2), 3),
                )
                if score < min_similarity:
                    continue
            if fit < 0.6 and kind not in ("text",):
                continue  # a name that fits but values that do not: not this field
            candidates.append((score, -rank, field_name, header, method))
    chosen: list[Mapping] = []
    used_fields: set[str] = set()
    used_headers: set[str] = set()
    for score, _rank, field_name, header, method in sorted(candidates, reverse=True):
        if field_name in used_fields or header in used_headers:
            continue
        used_fields.add(field_name)
        used_headers.add(header)
        chosen.append(Mapping(field_name, header, method, score))
    order_of = {name: i for i, (name, _) in enumerate(TABLES[table])}
    return sorted(chosen, key=lambda item: order_of[item.target])


def _table_score(table: str, mapped: Sequence[Mapping]) -> float:
    names = {item.target for item in mapped}
    if not all(key in names for key in KEYS[table]):
        return 0.0
    wanted = [name for name, _ in TABLES[table] if name not in VIRTUAL]
    covered = sum(1 for name in wanted if name in names)
    if table == "deductions.csv" and "period" in names:
        covered += sum(
            1 for name in ("period_start", "period_end") if name not in names
        )
    return round(covered / len(wanted), 3)


# ---------- the model, only when asked for and approved ----------


class _ModelMapping(BaseModel):
    target: str
    source: str
    confidence: float = Field(default=0.5, ge=0, le=1)


class _ModelAnswer(BaseModel):
    mappings: list[_ModelMapping]


MODEL_PROMPT = """You map the columns of a raw export to the fields of a standard table.
Answer only with columns that are in the list, each used once, and only when the
values fit the field. Leave a field out when no column fits."""


def ask_model(
    model: Any,
    table: str,
    missing: Sequence[str],
    headers: Sequence[str],
    samples: dict[str, list[str]],
) -> tuple[list[Mapping], dict[str, float]]:
    """Put the missing fields to the model. Returns mappings and what it cost."""

    from contract.model import Message, ModelError

    kinds = dict(TABLES[table])
    columns = "\n".join(
        f"- {header}: {', '.join(repr(v) for v in samples.get(header, [])[:4])}"
        for header in headers
    )
    fields = "\n".join(f"- {name} ({kinds[name]})" for name in missing)
    try:
        reply = model.complete(
            [
                Message(role="system", content=MODEL_PROMPT),
                Message(
                    role="user",
                    content=f"Table {table}. Fields still unmapped:\n{fields}\n\nColumns with sample values:\n{columns}",
                ),
            ],
            schema=_ModelAnswer,
            max_tokens=400,
            purpose=f"ingest map {table}",
        )
    except ModelError:
        return [], {"calls": 0, "cost_usd": 0.0}
    cost = {
        "calls": len(reply.calls),
        "cost_usd": round(sum(call.cost_usd for call in reply.calls), 6),
    }
    out = []
    for item in reply.parsed.mappings:
        if item.target in missing and item.source in headers:
            out.append(
                Mapping(item.target, item.source, "model", round(item.confidence, 2))
            )
    return out, cost


# ---------- files ----------


@dataclass
class FileReport:
    file: str
    table: str | None
    table_score: float
    rows_in: int = 0
    rows_out: int = 0
    grain: str = "row"
    mapping: list[Mapping] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    issues: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _read(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        return [h.strip() for h in reader.fieldnames or []], [
            {(k or "").strip(): (v or "") for k, v in row.items()} for row in reader
        ]


def _convert(kind: str, value: str, order: str) -> tuple[Any, bool]:
    """(standard value, read ok). An empty value is read ok as empty."""

    if not value.strip():
        # Empty stays empty: an unticked-and-unknown box is a data-quality fault for the
        # scan to find, never a "false" made up here.
        return "", True
    if kind == "date":
        day = parse_any_date(value, order)
        return (day.isoformat() if day else value), day is not None
    if kind == "money":
        money = parse_any_money(value)
        return (money if money is not None else value), money is not None
    if kind == "number":
        number = parse_number(value)
        return (number if number is not None else value), number is not None
    if kind == "bool":
        flag = parse_bool(value)
        return (
            "true" if flag else "false"
        ) if flag is not None else value, flag is not None
    if kind == "list":
        return parse_list(value), True
    if kind == "id":
        return value.strip(), True
    return value.strip(), True


def ingest(
    raw: Path,
    out: Path,
    *,
    date_order: str = DEFAULT_DATE_ORDER,
    min_similarity: float = 0.6,
    model: Any = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Read every CSV under raw, write the standard tables to out, return the report.

    model: pass one only when its use is approved; it is asked about the fields the
    free methods could not find, one call per file at most.
    """

    started = time.perf_counter()
    if out.resolve() == raw.resolve():
        raise ValueError("out must be a new folder, not the raw folder")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    reports: list[FileReport] = []
    unrecognised: list[str] = []
    tables: dict[str, list[dict[str, Any]]] = {}
    sources: dict[str, list[str]] = {}
    model_use = {"calls": 0, "cost_usd": 0.0}
    sales_keys: dict[tuple[str, str, str], str] = {}
    overlap = 0
    rolled = 0

    for path in sorted(raw.rglob("*.csv")):
        relative = path.relative_to(raw).as_posix()
        if relative.startswith(("_key/", ".")) or "/_key/" in relative:
            continue
        headers, rows = _read(path)
        samples = {h: [row.get(h, "") for row in rows[:50]] for h in headers}
        best: tuple[float, str, list[Mapping]] = (0.0, "", [])
        for table in TABLES:
            mapped = map_fields(
                table, headers, samples, min_similarity=min_similarity, order=date_order
            )
            score = _table_score(table, mapped)
            # A tie goes to the table that explains more of the file's columns: a
            # claims export also has a customer code and a text column, but it is
            # deductions, not retailers.
            if (score, len(mapped)) > (best[0], len(best[2])):
                best = (score, table, mapped)
        score, table, mapped = best
        if model is not None and table and score < 1.0:
            have = {item.target for item in mapped}
            free = [h for h in headers if h not in {item.source for item in mapped}]
            missing = [
                n for n, _ in TABLES[table] if n not in have and n not in VIRTUAL
            ]
            if missing and free:
                extra, cost = ask_model(model, table, missing, free, samples)
                model_use["calls"] += int(cost["calls"])
                model_use["cost_usd"] = round(
                    model_use["cost_usd"] + cost["cost_usd"], 6
                )
                kinds = dict(TABLES[table])
                mapped += [
                    m
                    for m in extra
                    if fits(samples[m.source], kinds[m.target], date_order) >= 0.6
                ]
                score = _table_score(table, mapped)
        if not table or score < 0.5:
            unrecognised.append(relative)
            continue
        report = FileReport(relative, table, score, rows_in=len(rows))
        kinds = dict(TABLES[table])
        by_target = {item.target: item for item in mapped}
        report.ignored = [h for h in headers if h not in {m.source for m in mapped}]
        report.missing = [
            name
            for name, _ in TABLES[table]
            if name not in by_target
            and name not in VIRTUAL
            and not (name in ("period_start", "period_end") and "period" in by_target)
        ]
        bad: dict[str, list[str]] = {}
        converted: list[dict[str, Any]] = []
        for row in rows:
            record: dict[str, Any] = {}
            for name, kind in TABLES[table]:
                item = by_target.get(name)
                if item is None:
                    continue
                value, ok = (
                    (row.get(item.source, ""), True)
                    if kind == "period"
                    else _convert(kind, row.get(item.source, ""), date_order)
                )
                if not ok:
                    bad.setdefault(name, []).append(row.get(item.source, ""))
                record[name] = value
            if "period" in record:
                span = parse_period(str(record.pop("period")), date_order)
                if span is None:
                    bad.setdefault("period", []).append(
                        row.get(by_target["period"].source, "")
                    )
                for name, day in zip(
                    ("period_start", "period_end"), span or (None, None), strict=True
                ):
                    if not record.get(name):
                        record[name] = day.isoformat() if day else ""
            converted.append(record)
        for mapping in mapped:
            if rows:
                mapping.sample_in = rows[0].get(mapping.source, "")
                first = converted[0]
                shown = first.get(mapping.target, first.get("period_start", ""))
                if mapping.target == "period":
                    shown = f"{first.get('period_start', '')} to {first.get('period_end', '')}"
                mapping.sample_out = str(shown)
        report.mapping = mapped
        for name, values in bad.items():
            report.issues.append(
                {
                    "field": name,
                    "kind": kinds.get(name, ""),
                    "count": len(values),
                    "examples": list(dict.fromkeys(values))[:3],
                    "what": f"{len(values)} values could not be read as {kinds.get(name, name)}; kept as written",
                }
            )
        if table == "sales_weekly.csv":
            converted, grain, collapsed = _weekly(converted, by_target)
            report.grain = grain
            rolled += collapsed
            kept = []
            for record in converted:
                key = (
                    str(record["week"]),
                    str(record["store_id"]),
                    str(record["product_id"]),
                )
                if key in sales_keys:
                    overlap += 1
                    if grain == "daily":  # bills beat an archive for the same week
                        kept.append(record)
                    continue
                sales_keys[key] = grain
                kept.append(record)
            converted = kept
        report.rows_out = len(converted)
        tables.setdefault(table, []).extend(converted)
        sources.setdefault(table, []).append(relative)
        reports.append(report)

    if "sales_weekly.csv" in tables and overlap:
        newest: dict[tuple[str, str, str], dict[str, Any]] = {}
        for record in tables["sales_weekly.csv"]:
            newest[
                (
                    str(record["week"]),
                    str(record["store_id"]),
                    str(record["product_id"]),
                )
            ] = record
        tables["sales_weekly.csv"] = list(newest.values())

    for table, rows in tables.items():
        names = [name for name, _ in COLUMNS[table]]
        with (out / table).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=names, extrasaction="ignore", lineterminator="\n"
            )
            writer.writeheader()
            for record in rows:
                writer.writerow({name: record.get(name, "") for name in names})
    if (raw / "agreements").exists():
        shutil.copytree(raw / "agreements", out / "agreements")
    if (raw / "meta.json").exists():
        shutil.copy2(raw / "meta.json", out / "meta.json")

    from shelfguard.quality import scan, summarise
    from shelfguard.upload import check_folder

    checks = [
        check.as_dict()
        for check in check_folder(out, fill_meta=not (out / "meta.json").exists())
    ]
    try:
        quality = summarise(scan(out, root))
    except (OSError, ValueError, KeyError) as exc:
        quality = [
            {
                "severity": "error",
                "file": "-",
                "kind": "scan_failed",
                "count": 1,
                "impact": str(exc),
            }
        ]
    report_data = {
        "raw": raw.as_posix(),
        "out": out.as_posix(),
        "date_order": date_order,
        "files": [item.as_dict() for item in reports],
        "unrecognised": unrecognised,
        "tables": {
            table: {
                "rows": len(rows),
                "from": sources[table],
                **(
                    {"daily_rows_rolled_up": rolled, "weeks_in_two_sources": overlap}
                    if table == "sales_weekly.csv"
                    else {}
                ),
            }
            for table, rows in tables.items()
        },
        "missing_tables": [name for name in COLUMNS if name not in tables],
        "checks": checks,
        "quality": quality,
        "model": {"used": model is not None, **model_use},
        "seconds": round(time.perf_counter() - started, 2),
    }
    (out / "standardize_report.json").write_text(
        json.dumps(report_data, indent=1, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    return report_data


def _weekly(
    rows: list[dict[str, Any]], by_target: dict[str, Mapping]
) -> tuple[list[dict[str, Any]], str, int]:
    """Daily rows to Monday weeks: units summed, price weighted by units."""

    days = {parse_any_date(str(row.get("week", ""))) for row in rows[:5000]}
    weekdays = {day.weekday() for day in days if day}
    if len(weekdays) <= 1:
        return rows, "weekly", 0
    sums: dict[tuple[str, str, str], list[float]] = {}
    for row in rows:
        day = parse_any_date(str(row.get("week", "")))
        if day is None:
            continue
        week = (day - timedelta(days=day.weekday())).isoformat()
        key = (week, str(row.get("store_id", "")), str(row.get("product_id", "")))
        units = float(row.get("units") or 0)
        price = float(row.get("price") or 0) if "price" in by_target else 0.0
        total = sums.setdefault(key, [0.0, 0.0, 0.0, 0.0])
        total[0] += units
        total[1] += units * price
        total[2] += price
        total[3] += 1
    out = []
    for (week, store, product), (units, value, prices, count) in sorted(sums.items()):
        price = value / units if units else (prices / count if count else 0.0)
        price = round(price, 2)
        out.append(
            {
                "week": week,
                "store_id": store,
                "product_id": product,
                "units": int(units) if units.is_integer() else round(units, 3),
                "price": int(price) if price.is_integer() else price,
            }
        )
    return out, "daily", len(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Raw silo exports -> the standard folder"
    )
    parser.add_argument("--raw", type=Path, default=Path("data/silos"))
    parser.add_argument("--out", type=Path, default=Path("data/standardized"))
    parser.add_argument("--date-order", default=None)
    args = parser.parse_args(argv)
    from shelfguard.rules_config import load_rules

    rules = load_rules()
    settings = rules["ingest"]
    report = ingest(
        args.raw,
        args.out,
        date_order=args.date_order or str(rules["standardize"]["date_order"]),
        min_similarity=float(settings["min_similarity"]),
    )
    for item in report["files"]:
        how = ", ".join(
            f"{m['target']}<-{m['source']} ({m['method']})" for m in item["mapping"]
        )
        print(
            f"{item['file']} -> {item['table']} [{item['grain']}] {item['rows_in']} -> {item['rows_out']} rows: {how}"
        )
        for issue in item["issues"]:
            print(f"    issue: {issue['field']}: {issue['what']} {issue['examples']}")
    if report["unrecognised"]:
        print("not recognised:", ", ".join(report["unrecognised"]))
    failed = [c for c in report["checks"] if c["status"] == "fail"]
    print(
        f"checks: {len(report['checks']) - len(failed)} pass, {len(failed)} fail; {report['seconds']} s"
    )
    for check in failed:
        print(f"    FAIL {check['title']}: {check['detail']}")
    print(f"report: {args.out / 'standardize_report.json'}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
