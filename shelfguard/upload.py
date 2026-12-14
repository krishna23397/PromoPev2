"""Uploaded data: put the files in a folder of their own, then check it against data/SCHEMA.md.

The desk's Configure page sends the files (a data folder, loose files, or a .zip of a
folder). `place` decides where each one goes and skips what is not data; `check_folder`
runs the schema checks. Every check must pass before a run may use the folder.

The checks are about shape, not quality: every file is there, every column is there,
ids are filled in, and the dates, amounts and numbers can be read. A few bad rows are
the data-quality page's business (the generator plants some on purpose), so a column
fails only when more than MAX_BAD_SHARE of its filled-in values cannot be read.

An answer key (`_key/`) is never written: an upload is run, not scored.
"""

from __future__ import annotations

import csv
import io
import json
import re
import shutil
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from shelfguard.csvdata import money, parse_bool, parse_float
from shelfguard.standardize import parse_date

MAX_BYTES = 50 * 1024 * 1024
# A .zip may unpack to more than it weighs; past this it is refused, not unpacked
MAX_UNZIPPED = 4 * MAX_BYTES
MAX_BAD_SHARE = 0.05
KEEP_UPLOADS = 5

# file -> (column, kind), in SCHEMA.md's order. Kinds: id, text, date, money, number, bool
COLUMNS: dict[str, list[tuple[str, str]]] = {
    "retailers.csv": [("retailer_id", "id"), ("name", "text")],
    "stores.csv": [
        ("store_id", "id"),
        ("retailer_id", "id"),
        ("region", "text"),
        ("cluster", "text"),
    ],
    "products.csv": [
        ("product_id", "id"),
        ("brand", "text"),
        ("category", "text"),
        ("list_price", "number"),
    ],
    "deductions.csv": [
        ("deduction_id", "id"),
        ("retailer_id", "id"),
        ("invoice_id", "text"),
        ("date", "date"),
        ("period_start", "date"),
        ("period_end", "date"),
        ("amount", "money"),
        ("stores_cited", "text"),
        ("reference_text", "text"),
    ],
    "visits.csv": [
        ("visit_id", "id"),
        ("store_id", "id"),
        ("date", "date"),
        ("display_present", "bool"),
        ("shelf_share_pct", "number"),
        ("promo_price_seen", "bool"),
        ("out_of_stock", "bool"),
        ("rep_notes", "text"),
    ],
    "sales_weekly.csv": [
        ("week", "date"),
        ("store_id", "id"),
        ("product_id", "id"),
        ("units", "number"),
        ("price", "number"),
    ],
}
OPTIONAL = {
    "field_executives.csv": [("rep_id", "id"), ("name", "text"), ("region", "text")],
}
# Ids that name one row each: a repeat is a broken file, not a data-quality fault
UNIQUE = {
    "retailers.csv": "retailer_id",
    "stores.csv": "store_id",
    "products.csv": "product_id",
    "deductions.csv": "deduction_id",
}
# Links between files that must mostly hold for the run to mean anything
LINKS = [
    ("deductions.csv", "retailer_id", "retailers.csv", "retailer_id"),
    ("stores.csv", "retailer_id", "retailers.csv", "retailer_id"),
    ("visits.csv", "store_id", "stores.csv", "store_id"),
]
KNOWN = {*COLUMNS, *OPTIONAL, "meta.json"}
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\- ]*$")


@dataclass
class Check:
    id: str
    title: str
    passed: bool
    detail: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "status": "pass" if self.passed else "fail",
            "detail": self.detail,
        }


def place(name: str) -> str | None:
    """Where an uploaded file goes in the data folder, or None to skip it.

    Folder names are dropped except that an .md file always goes to agreements/.
    Anything under `_key/` or a hidden folder is skipped.
    """

    parts = [
        p for p in PurePosixPath(name.replace("\\", "/")).parts if p not in ("", "/")
    ]
    if not parts or any(p == ".." for p in parts):
        return None
    if any(p.startswith(("_", ".")) for p in parts[:-1]):
        return None
    base = parts[-1]
    if not _SAFE_NAME.match(base):
        return None
    if base.lower().endswith(".md"):
        return f"agreements/{base}"
    lower = base.lower()
    return lower if lower in KNOWN else None


def new_folder(root: Path, under: str = "uploads", prefix: str = "upload") -> Path:
    """A fresh folder under data/<under>/ named by its prefix and the time."""

    parent = root / "data" / under
    parent.mkdir(parents=True, exist_ok=True)
    folder = parent / f"{prefix}-{datetime.now():%Y%m%d-%H%M%S-%f}"
    folder.mkdir()
    return folder


def prune(root: Path, keep: Iterable[Path] = (), under: str = "uploads") -> None:
    """Keep the newest KEEP_UPLOADS folders under data/<under>/, and any a run is using."""

    parent = root / "data" / under
    if not parent.is_dir():
        return
    kept = {Path(p).resolve() for p in keep}
    folders = sorted(
        (p for p in parent.iterdir() if p.is_dir()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old in folders[KEEP_UPLOADS:]:
        if old.resolve() not in kept:
            shutil.rmtree(old, ignore_errors=True)


def save_files(folder: Path, files: list[tuple[str, bytes]]) -> dict[str, Any]:
    """Write the uploaded files into folder; a .zip is unpacked by the same rules.

    Returns what was written and what was skipped, with the reason.
    """

    written: dict[str, int] = {}
    skipped: list[dict[str, str]] = []

    def put(name: str, data: bytes) -> None:
        target = place(name)
        if target is None:
            why = (
                "answer keys are never read"
                if "_key" in name.replace("\\", "/").split("/")
                else "not a data file"
            )
            skipped.append({"name": name, "why": why})
            return
        path = folder / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        written[target] = len(data)

    for name, data in files:
        if name.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    members = [m for m in archive.infolist() if not m.is_dir()]
                    if sum(m.file_size for m in members) > MAX_UNZIPPED:
                        skipped.append(
                            {"name": name, "why": "unpacks to more than 200 MB"}
                        )
                        continue
                    for member in members:
                        put(member.filename, archive.read(member))
            except zipfile.BadZipFile:
                skipped.append({"name": name, "why": "not a readable .zip"})
            continue
        put(name, data)
    return {
        "files": [{"name": k, "bytes": v} for k, v in sorted(written.items())],
        "skipped": skipped,
    }


def _readable(kind: str) -> Callable[[str], bool]:
    def date_ok(v: str) -> bool:
        return parse_date(v) is not None

    def money_ok(v: str) -> bool:
        try:
            money(v)
            return True
        except ValueError:
            return False

    def number_ok(v: str) -> bool:
        try:
            parse_float(v.replace(",", ""))
            return True
        except ValueError:
            return False

    def bool_ok(v: str) -> bool:
        try:
            parse_bool(v)
            return True
        except ValueError:
            return False

    return {
        "date": date_ok,
        "money": money_ok,
        "number": number_ok,
        "bool": bool_ok,
    }.get(kind, lambda v: True)


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    rows = list(reader)
    return [h.strip() for h in reader.fieldnames or []], rows


def _check_table(
    name: str, columns: list[tuple[str, str]], path: Path
) -> tuple[Check, list[dict[str, str]]]:
    title = f"{name}: columns and values"
    if not path.exists():
        return Check(
            name, title, False, f"{name} is missing. Add it to the upload."
        ), []
    try:
        header, rows = _read_csv(path)
    except UnicodeDecodeError:
        return Check(
            name, title, False, f"{name} is not UTF-8 text. Save it as CSV (UTF-8)."
        ), []
    except csv.Error as exc:
        return Check(name, title, False, f"{name} is not a readable CSV: {exc}."), []
    missing = [col for col, _ in columns if col not in header]
    if missing:
        return (
            Check(
                name,
                title,
                False,
                f"Missing column{'s' if len(missing) > 1 else ''}: {', '.join(missing)}. "
                f"Expected: {', '.join(col for col, _ in columns)}.",
            ),
            [],
        )
    if not rows:
        return Check(name, title, False, f"{name} has its header but no rows."), []
    problems = []
    for col, kind in columns:
        values = [
            (i, (row.get(col) or "").strip()) for i, row in enumerate(rows, start=2)
        ]
        if kind == "id":
            blank = [i for i, v in values if not v]
            if blank:
                problems.append(
                    f"{col} is empty on {len(blank)} row{'s' if len(blank) > 1 else ''} (line {blank[0]})"
                )
            continue
        ok = _readable(kind)
        filled = [(i, v) for i, v in values if v]
        bad = [(i, v) for i, v in filled if not ok(v)]
        if filled and len(bad) > MAX_BAD_SHARE * len(filled):
            line, value = bad[0]
            problems.append(
                f"{col} cannot be read as a {kind} on {len(bad)} of {len(filled)} rows "
                f"(line {line}: {value[:30]!r})"
            )
    unique = UNIQUE.get(name)
    if unique:
        seen: set[str] = set()
        repeats = []
        for row in rows:
            key = (row.get(unique) or "").strip()
            if key and key in seen:
                repeats.append(key)
            seen.add(key)
        if repeats:
            problems.append(
                f"{unique} repeats: {', '.join(sorted(set(repeats))[:5])}"
                + (" …" if len(set(repeats)) > 5 else "")
            )
    if problems:
        return Check(name, title, False, "; ".join(problems) + "."), rows
    return Check(
        name, title, True, f"{len(rows):,} rows, all {len(columns)} columns."
    ), rows


def check_folder(
    folder: Path, total_bytes: int | None = None, *, fill_meta: bool = False
) -> list[Check]:
    """Every schema check on a data folder, in a fixed order.

    fill_meta: write a default meta.json when there is none (an upload's own folder only).
    """

    checks: list[Check] = []
    if total_bytes is not None:
        checks.append(
            Check(
                "size",
                "Within 50 MB",
                total_bytes <= MAX_BYTES,
                f"{total_bytes / 1024 / 1024:.1f} MB uploaded"
                + ("." if total_bytes <= MAX_BYTES else "; the limit is 50 MB."),
            )
        )
    tables: dict[str, list[dict[str, str]]] = {}
    for name, columns in COLUMNS.items():
        check, rows = _check_table(name, columns, folder / name)
        checks.append(check)
        if check.passed:
            tables[name] = rows
    for name, columns in OPTIONAL.items():
        if (folder / name).exists():
            check, rows = _check_table(name, columns, folder / name)
            checks.append(check)

    # Links between files
    for child, col, parent, key in LINKS:
        if child not in tables or parent not in tables:
            continue
        known = {(r.get(key) or "").strip() for r in tables[parent]}
        values = [(r.get(col) or "").strip() for r in tables[child]]
        values = [v for v in values if v]
        unknown = [v for v in values if v not in known]
        ok = len(unknown) <= MAX_BAD_SHARE * max(1, len(values))
        checks.append(
            Check(
                f"link-{child}-{col}",
                f"{child} {col} is in {parent}",
                ok,
                f"All {len(values):,} found."
                if not unknown
                else f"{len(unknown):,} of {len(values):,} not in {parent}, e.g. {unknown[0]}"
                + (
                    "."
                    if ok
                    else f". More than {int(MAX_BAD_SHARE * 100)}% is too many: are these files from one data set?"
                ),
            )
        )

    checks.append(_check_agreements(folder, tables.get("stores.csv", [])))
    checks.append(_check_meta(folder, fill_meta))
    return checks


def _check_agreements(folder: Path, stores: list[dict[str, str]]) -> Check:
    title = "Agreements can be read"
    docs = (
        sorted((folder / "agreements").glob("*.md"))
        if (folder / "agreements").is_dir()
        else []
    )
    if not docs:
        return Check(
            "agreements",
            title,
            False,
            "No agreement files. Add the agreements folder (one .md per deal and amendment).",
        )
    for doc in docs:
        try:
            doc.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return Check("agreements", title, False, f"{doc.name} is not UTF-8 text.")
    from shelfguard.agreements import read_folder

    try:
        read = read_folder(folder / "agreements", stores)
    except Exception as exc:  # any reader failure is the upload's problem, said plainly
        return Check(
            "agreements", title, False, f"The agreements could not be read: {exc}."
        )
    if not read.views:
        return Check(
            "agreements",
            title,
            False,
            f"{len(docs)} files, but no agreement could be read from them: "
            "each needs at least its id, retailer, dates and fee.",
        )
    incomplete = len(read.incomplete)
    return Check(
        "agreements",
        title,
        True,
        f"{len(read.views)} agreements from {len(docs)} files"
        + (
            f"; {incomplete} with a missing term go to the data-quality page."
            if incomplete
            else "."
        ),
    )


DEFAULT_LIMIT_INR = 200_000  # the statement's auto-file limit (data/SCHEMA.md)


def _check_meta(folder: Path, fill: bool) -> Check:
    """meta.json gives the auto-file limit (the run needs it) and the as-of date.

    When the upload has none, one is written with the statement's limit and no as-of
    date (so no visit counts as in the future), and the check says so.
    """

    title = "meta.json: limit and as-of date"
    path = folder / "meta.json"
    if not path.exists() and not fill:
        return Check(
            "meta",
            title,
            False,
            'meta.json is missing. Add one with the limit, e.g. {"params": {"auto_file_limit_inr": 200000}}.',
        )
    if not path.exists():
        path.write_text(
            json.dumps(
                {
                    "params": {"auto_file_limit_inr": DEFAULT_LIMIT_INR},
                    "written_by": "upload",
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return Check(
            "meta",
            title,
            True,
            "Not in the upload: written with the statement's limit of ₹2,00,000 and no as-of date.",
        )
    try:
        meta = json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return Check("meta", title, False, f"meta.json is not valid JSON: {exc}.")
    if not isinstance(meta, dict):
        return Check("meta", title, False, "meta.json must be a JSON object.")
    as_of = meta.get("as_of_date")
    if as_of:
        try:
            date.fromisoformat(str(as_of)[:10])
        except ValueError:
            return Check(
                "meta", title, False, f"as_of_date {as_of!r} must be YYYY-MM-DD."
            )
    params = meta.get("params")
    limit = params.get("auto_file_limit_inr") if isinstance(params, dict) else None
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
        return Check(
            "meta",
            title,
            False,
            'params.auto_file_limit_inr must be a whole number of rupees, e.g. {"params": {"auto_file_limit_inr": 200000}}.',
        )
    return Check(
        "meta", title, True, f"Limit ₹{limit:,}; as of {as_of or 'not given'}."
    )
