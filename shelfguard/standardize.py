"""The standardized layer: written dates, money and percentages in one form.

Agreements are written by people, so the same term arrives many ways:
"1st Nov 2025", "16/10/2025", "December 19, 2025", "2026-05-12", "Nov 2025";
"Rs. 223000", "₹2,23,000", "₹1.2 lakh", "INR 93,000"; "75 percent", "85%",
"70 per cent". Everything downstream reads the canonical form only: ISO dates,
integer rupees, integer percent.

A slash or dashed day-month date is ambiguous ("03/04/2026"). The order is a
rule (`standardize.date_order` in usecase/rules.yaml): DMY by default, as the
agreements are Indian; MDY for a US-style feed. A date that cannot exist
("30th Feb 2026") is reported, never guessed.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date

DATE_ORDERS = ("DMY", "MDY")
DEFAULT_DATE_ORDER = "DMY"

MONTHS = {
    name: index
    for index in range(1, 13)
    for name in (
        calendar.month_name[index].lower(),
        calendar.month_abbr[index].lower(),
    )
}
MONTHS["sept"] = 9
_MONTH = r"(?P<{name}>" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?"
_ORD = r"(?:st|nd|rd|th)?"

# One alternation, tried left to right at each position, so a longer form wins.
_DATE = re.compile(
    "|".join(
        [
            r"(?P<iso>\b(?P<iy>\d{4})-(?P<im>\d{1,2})-(?P<id>\d{1,2})\b)",
            r"(?P<num>\b(?P<na>\d{1,2})[/.-](?P<nb>\d{1,2})[/.-](?P<ny>\d{4})\b)",
            rf"(?P<dmy>\b(?P<dd>\d{{1,2}}){_ORD}\s+{_MONTH.format(name='dm')},?\s+(?P<dy>\d{{4}})\b)",
            rf"(?P<mdy>\b{_MONTH.format(name='mm')}\s+(?P<md>\d{{1,2}}){_ORD},?\s+(?P<my>\d{{4}})\b)",
            rf"(?P<mon>\b{_MONTH.format(name='om')}(?:,?\s+(?P<oy>\d{{4}})|\s*['’](?P<oy2>\d{{2}}))\b)",
        ]
    ),
    re.IGNORECASE,
)


@dataclass(frozen=True)
class WrittenDate:
    """One date as written. `day` is None for a month-only date ("Nov 2025")."""

    raw: str
    year: int
    month: int
    day: int | None
    valid: bool

    def first(self) -> date | None:
        if not self.valid:
            return None
        return date(self.year, self.month, self.day or 1)

    def last(self) -> date | None:
        if not self.valid:
            return None
        if self.day is not None:
            return date(self.year, self.month, self.day)
        return date(
            self.year, self.month, calendar.monthrange(self.year, self.month)[1]
        )


def _written(raw: str, year: int, month: int, day: int | None) -> WrittenDate:
    if year < 100:
        year += 2000
    valid = 1 <= month <= 12 and (
        day is None or 1 <= day <= calendar.monthrange(year, month)[1]
    )
    return WrittenDate(raw, year, month, day, valid)


def find_dates(text: str, order: str = DEFAULT_DATE_ORDER) -> list[WrittenDate]:
    """Every date in the text, in reading order, impossible ones included (valid=False)."""

    if order not in DATE_ORDERS:
        raise ValueError(f"date order {order!r}; use one of {DATE_ORDERS}")
    found: list[WrittenDate] = []
    for match in _DATE.finditer(text or ""):
        groups = match.groupdict()
        raw = match.group(0)
        if groups["iso"]:
            found.append(
                _written(raw, int(groups["iy"]), int(groups["im"]), int(groups["id"]))
            )
        elif groups["num"]:
            a, b = int(groups["na"]), int(groups["nb"])
            day, month = (a, b) if order == "DMY" else (b, a)
            found.append(_written(raw, int(groups["ny"]), month, day))
        elif groups["dmy"]:
            found.append(
                _written(
                    raw,
                    int(groups["dy"]),
                    MONTHS[groups["dm"].lower()],
                    int(groups["dd"]),
                )
            )
        elif groups["mdy"]:
            found.append(
                _written(
                    raw,
                    int(groups["my"]),
                    MONTHS[groups["mm"].lower()],
                    int(groups["md"]),
                )
            )
        elif groups["mon"]:
            found.append(
                _written(
                    raw,
                    int(groups["oy"] or groups["oy2"]),
                    MONTHS[groups["om"].lower()],
                    None,
                )
            )
    return found


def parse_date(text: str, order: str = DEFAULT_DATE_ORDER) -> date | None:
    """The first valid date in the text, or None."""

    for item in find_dates(text, order):
        if item.valid:
            return item.first()
    return None


_MONEY = re.compile(
    r"(?:₹|\brs\.?|\binr\b)\s*(?P<amount>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>lakhs?|lacs?|crores?)?"
    # "1.5 lakh" needs no Rs: the unit says it is money.
    r"|(?<![\w.])(?P<bare>\d+(?:\.\d+)?)\s*(?P<bareunit>lakhs?|lacs?|crores?)\b",
    re.IGNORECASE,
)
_UNIT = {"lakh": 100_000, "lac": 100_000, "crore": 10_000_000}


def parse_money(text: str) -> int | None:
    """Integer rupees: "Rs. 223000", "₹2,23,000", "₹1.2 lakh", "INR 93,000"."""

    match = _MONEY.search(text or "")
    if not match:
        return None
    amount = float((match.group("amount") or match.group("bare")).replace(",", ""))
    unit = (match.group("unit") or match.group("bareunit") or "").lower().rstrip("s")
    return round(amount * _UNIT.get(unit, 1))


_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent\b|per\s+cent\b)", re.IGNORECASE)


def parse_percent(text: str) -> int | None:
    match = _PERCENT.search(text or "")
    return round(float(match.group(1))) if match else None
