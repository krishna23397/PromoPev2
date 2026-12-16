"""Fix a data error from the app: change one cell, drop a copied row, or correct a deal's terms.

Only the errors the Review data gate holds are fixable here, and only in the files a run
reads: visits.csv, deductions.csv and the agreement documents. Every fix

- checks the row still says what the page showed (the line, its id, the old value),
- checks the new value the same way the data-quality scan would,
- keeps the file as it was in <data>/.fixes/ and adds one line to .fixes/log.jsonl,
- changes nothing else. The answer key (_key) is never touched.

A deal is corrected by adding a "Corrections made in ShelfGuard" table at the end of its
document: the parser lets later lines win, and the signed text stays as it was.
"""

from __future__ import annotations

import csv
import io
import json
import re
import shutil
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from shelfguard.agreements import parse_terms

FIXES = ".fixes"
_CSV_FILES = {"visits.csv", "deductions.csv"}
_AGREEMENT = re.compile(r"^agreements/A\d{3,}(?:_amend_\d+)?\.md$")
_BOOLS = {"true", "false", ""}
EDITABLE = {
    "visits.csv": {
        "shelf_share_pct",
        "display_present",
        "promo_price_seen",
        "out_of_stock",
        "date",
        "store_id",
    },
}
TERMS = {
    "monthly_fee_inr": "Monthly fee",
    "compliance_threshold_pct": "Compliance target",
    "shelf_share_pct": "Agreed shelf share",
}
_HEADING = "## Corrections made in ShelfGuard"


class FixError(ValueError):
    """The fix was refused: the message says why, in words a person can act on."""


def _path(data_dir: Path, file: str) -> Path:
    if "_key" in file.split("/") or ".." in file.split("/"):
        raise FixError("that file cannot be changed from the app")
    if file not in _CSV_FILES and not _AGREEMENT.match(file):
        raise FixError(f"{file} cannot be changed from the app")
    root = data_dir.resolve()
    path = (root / file).resolve()
    if root not in path.parents or not path.is_file():
        raise FixError(f"{file} is not in the data folder")
    return path


def _keep(data_dir: Path, path: Path, entry: dict[str, Any]) -> None:
    """Keep the file as it was, and log the fix."""

    folder = data_dir / FIXES
    folder.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    copy = folder / f"{stamp}_{path.name}"
    shutil.copy2(path, copy)
    entry = {"at": stamp, **entry, "backup": copy.name}
    with (folder / "log.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _read_csv(path: Path) -> tuple[list[list[str]], str]:
    raw = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in raw.split("\n", 1)[0] + "\n" else "\n"
    return list(csv.reader(io.StringIO(raw, newline=""))), newline


def _write_csv(path: Path, rows: list[list[str]], newline: str) -> None:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator=newline).writerows(rows)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(buffer.getvalue().encode("utf-8"))
    tmp.replace(path)


def _row(rows: list[list[str]], line: int, record: str, file: str) -> list[str]:
    if not 2 <= line <= len(rows):
        raise FixError(f"{file} has no line {line}; the file changed. Reload the page.")
    row = rows[line - 1]
    if not row or row[0] != record:
        raise FixError(
            f"line {line} of {file} is no longer {record}; the file changed. Reload the page."
        )
    return row


def check_value(column: str, value: str) -> str:
    """The value as it will be written, or FixError if the scan would still flag it."""

    value = value.strip()
    if column == "shelf_share_pct":
        if value == "":
            return ""
        try:
            number = float(value)
        except ValueError:
            raise FixError("shelf share must be a number from 0 to 100") from None
        if not 0 <= number <= 100:
            raise FixError("shelf share must be from 0 to 100")
        return f"{number:g}"
    if column in {"display_present", "promo_price_seen", "out_of_stock"}:
        if value.lower() not in _BOOLS:
            raise FixError(f"{column} must be true, false or empty")
        return value.lower()
    if column == "date":
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            raise FixError("the date must be written as YYYY-MM-DD") from None
    if column == "store_id":
        if not re.fullmatch(r"S\d{4}", value.upper()):
            raise FixError("a store id looks like S0008")
        return value.upper()
    raise FixError(f"{column} cannot be changed from the app")


def set_cell(
    data_dir: Path,
    file: str,
    line: int,
    record: str,
    column: str,
    old: str,
    value: str,
    by: str = "",
) -> dict[str, Any]:
    """Change one value of one row: line `line` (1 = the header) must still be `record`."""

    if column not in EDITABLE.get(file, set()):
        raise FixError(f"{column} in {file} cannot be changed from the app")
    path = _path(data_dir, file)
    rows, newline = _read_csv(path)
    row = _row(rows, line, record, file)
    if column not in rows[0]:
        raise FixError(f"{file} has no column {column}")
    index = rows[0].index(column)
    current = row[index] if index < len(row) else ""
    if current != old:
        raise FixError(
            f"{column} on line {line} is now {current!r}, not {old!r}; the file changed. Reload the page."
        )
    new = check_value(column, value)
    if new == current:
        raise FixError(f"{column} is already {current!r}")
    if column == "store_id" and file == "visits.csv":
        stores = data_dir / "stores.csv"
        if stores.exists():
            known = {r[0] for r in _read_csv(stores)[0][1:] if r}
            if new not in known:
                raise FixError(f"{new} is not in stores.csv")
    _keep(
        data_dir,
        path,
        {
            "by": by,
            "file": file,
            "line": line,
            "record": record,
            "action": "set",
            "column": column,
            "old": current,
            "new": new,
        },
    )
    while len(row) <= index:
        row.append("")
    row[index] = new
    _write_csv(path, rows, newline)
    return {
        "ok": True,
        "message": f"{column} on line {line} of {file} ({record}) changed from {current or '(empty)'} to {new or '(empty)'}.",
    }


def delete_copy(
    data_dir: Path, file: str, line: int, record: str, by: str = ""
) -> dict[str, Any]:
    """Drop one row of a duplicated id. Only a copy can go: another line must keep the id."""

    path = _path(data_dir, file)
    if not file.endswith(".csv"):
        raise FixError("only a row of a CSV file can be removed")
    rows, newline = _read_csv(path)
    row = _row(rows, line, record, file)
    others = [
        n for n, r in enumerate(rows[1:], start=2) if r and r[0] == record and n != line
    ]
    if not others:
        raise FixError(f"{record} appears only once, so line {line} is not a copy")
    _keep(
        data_dir,
        path,
        {
            "by": by,
            "file": file,
            "line": line,
            "record": record,
            "action": "delete_copy",
            "old": ",".join(row),
            "kept_line": others[0],
        },
    )
    del rows[line - 1]
    _write_csv(path, rows, newline)
    return {
        "ok": True,
        "message": f"Removed line {line} of {file}, the copy of {record}. The other copy stays.",
    }


def _when(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise FixError(f"{field} must be written as YYYY-MM-DD") from None


def correct_terms(
    data_dir: Path, file: str, values: dict[str, str], by: str = ""
) -> dict[str, Any]:
    """Add the corrected terms to the end of a deal's document, then check they read back."""

    path = _path(data_dir, file)
    if not file.endswith(".md"):
        raise FixError("terms are corrected in an agreement document")
    values = {k: str(v).strip() for k, v in values.items() if str(v).strip()}
    unknown = set(values) - set(TERMS) - {"start_date", "end_date"}
    if unknown:
        raise FixError(f"{', '.join(sorted(unknown))} cannot be corrected from the app")
    if not values:
        raise FixError("enter the corrected terms")
    rows: list[str] = []
    expect: dict[str, str] = {}
    if "monthly_fee_inr" in values:
        try:
            fee = int(float(values["monthly_fee_inr"].replace(",", "")))
        except ValueError:
            raise FixError("the monthly fee must be a number of rupees") from None
        if fee <= 0:
            raise FixError("the monthly fee must be more than zero")
        rows.append(f"| {TERMS['monthly_fee_inr']} | INR {fee:,} |")
        expect["monthly_fee_inr"] = str(fee)
    for key in ("compliance_threshold_pct", "shelf_share_pct"):
        if key in values:
            try:
                pct = float(values[key])
            except ValueError:
                raise FixError(f"{TERMS[key].lower()} must be a percent") from None
            if not 0 < pct <= 100:
                raise FixError(f"{TERMS[key].lower()} must be from 1 to 100 percent")
            rows.append(f"| {TERMS[key]} | {pct:g} percent |")
            expect[key] = f"{pct:g}"
    if "start_date" in values or "end_date" in values:
        if not ("start_date" in values and "end_date" in values):
            raise FixError("enter both the start and the end of the term")
        start = _when(values["start_date"], "the start")
        end = _when(values["end_date"], "the end")
        if end < start:
            raise FixError("the term must end after it starts")
        rows.append(f"| Term | {start.day} {start:%B %Y} – {end.day} {end:%B %Y} |")
        expect["start_date"], expect["end_date"] = start.isoformat(), end.isoformat()
    text = path.read_text(encoding="utf-8")
    if _HEADING in text and text.rstrip().endswith("|"):
        new = text.rstrip() + "\n" + "\n".join(rows) + "\n"
    else:
        new = (
            text.rstrip()
            + f"\n\n{_HEADING}\n\n| Term | Detail |\n|---|---|\n"
            + "\n".join(rows)
            + "\n"
        )
    read, _quotes = parse_terms(new)
    wrong = {
        k: read.get(k)
        for k, v in expect.items()
        if (read.get(k) or "").rstrip("0").rstrip(".") != v.rstrip("0").rstrip(".")
    }
    if wrong:
        raise FixError(f"the corrected terms did not read back as entered: {wrong}")
    _keep(
        data_dir,
        path,
        {"by": by, "file": file, "action": "correct_terms", "new": expect},
    )
    tmp = path.with_suffix(".md.tmp")
    tmp.write_text(new, encoding="utf-8")
    tmp.replace(path)
    said = ", ".join(
        f"{TERMS.get(k, k.replace('_', ' '))} {v}" for k, v in expect.items()
    )
    return {"ok": True, "message": f"Added the corrected terms to {file}: {said}."}


def history(data_dir: Path, limit: int = 50) -> list[dict[str, Any]]:
    log = data_dir / FIXES / "log.jsonl"
    if not log.exists():
        return []
    lines = log.read_text(encoding="utf-8").splitlines()[-limit:]
    return [json.loads(line) for line in reversed(lines) if line.strip()]
