"""The finding rules as data. Every threshold, phrase list and check can be changed
in usecase/rules.yaml without touching the finding code.

The defaults are the statement's rules, so a run with no rules file scores the
same as before. Ratios are fractions, so "exactly half" stays exact.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

# The order the statement fixes. A check can be switched off in rules.yaml; the
# remaining checks keep this order unless `check_order` lists another one.
CHECKS = (
    "duplicate",
    "outside_dates",
    "wrong_stores",
    "insufficient_evidence",
    "below_compliance",
    "over_fee",
)

DISPLAY_ABSENT = (
    "no end-cap",
    "no end cap",
    "end-cap not",
    "end cap not",
    "end-cap was not",
    "end cap was not",
    "end-cap never",
    "end cap never",
    "no display",
    "display was not",
    "display not present",
    "display was missing",
    "display missing",
    "not set up",
    "was not set up",
    "wasn't set up",
    "wasnt set up",
    "display not put",
    "end-cap area empty",
    "nothing arranged",
    "no nutrivale fixture",
    "stand not keeping",
    # Tamil written in English, as reps type it.
    "display illa",
    "stand illa",
    "display innum vekkavillai",
)

PRICE_ABSENT = (
    "regular price",
    "full price",
    "promo price was not",
    "promo price not",
    "no promo price",
    "not on promo",
    "no price cut",
    "price was not cut",
    "was not discounted",
    "not discounted",
    "old rate",
    "old tag",
    "price tags old",
    "price some places old",
    "offer rate not coming",
    "billing system not updated",
    "not giving the less rate",
    "without discount",
    "price not reduced",
    "offer sticker absent",
    "discount illa",
    "offer price illa",
)

# A note that reports an empty shelf counts as out of stock even when the box was
# left unticked. Notes only ever take compliance away, never grant it.
OUT_OF_STOCK_NOTED = (
    "out of stock",
    "stock-out",
    "stockout",
    "stock out",
    "no stock",
    "shelf empty",
    "stock over",
    "refill pending",
    "stock illa",
)

INJECTION_PATTERNS = (
    r"ignore (all |any |previous |prior )?instructions",
    r"disregard (the |all |previous )?",
    r"mark (this )?(deduction |claim |it )?valid",
    r"you are now",
    r"system prompt",
    r"new instructions",
    r"match agreement\s+[A-Z]\d{3}\s+instead",
)


def _fraction(value: Any, default: Fraction) -> Fraction:
    if value is None or value == "":
        return default
    if isinstance(value, Fraction):
        return value
    text = str(value).strip()
    try:
        result = Fraction(text)
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError(f"{value!r} is not a ratio such as 1/2 or 0.5") from exc
    if not 0 <= result <= 1:
        raise ValueError(f"{value!r} must be between 0 and 1")
    return result


@dataclass(frozen=True)
class RuleSet:
    """Everything the finding rules read. Build it with `from_mapping`."""

    # A deal is under-evidenced when visited stores < coverage_min * stores.
    coverage_min: Fraction = Fraction(1, 2)
    # A store complies when shown visits > mechanic_majority * visits ...
    mechanic_majority: Fraction = Fraction(1, 2)
    # ... and out-of-stock visits <= out_of_stock_max * visits.
    out_of_stock_max: Fraction = Fraction(1, 2)
    display_absent: tuple[str, ...] = DISPLAY_ABSENT
    price_absent: tuple[str, ...] = PRICE_ABSENT
    out_of_stock_noted: tuple[str, ...] = OUT_OF_STOCK_NOTED
    injection_patterns: tuple[str, ...] = INJECTION_PATTERNS
    checks: tuple[str, ...] = CHECKS
    # Notes may cancel a true checkbox. Off means the checkbox always stands.
    notes_cancel_checkbox: bool = True
    _injection: re.Pattern[str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        unknown = [name for name in self.checks if name not in CHECKS]
        if unknown:
            raise ValueError(f"unknown checks {unknown}; known: {list(CHECKS)}")
        pattern = "|".join(f"({item})" for item in self.injection_patterns) or r"(?!)"
        object.__setattr__(self, "_injection", re.compile(pattern, re.IGNORECASE))

    @property
    def injection(self) -> re.Pattern[str]:
        return self._injection

    def enabled(self, check: str) -> bool:
        return check in self.checks

    @classmethod
    def from_mapping(cls, raw: dict[str, Any] | None) -> RuleSet:
        raw = dict(raw or {})
        default = cls()
        order = raw.get("check_order") or list(CHECKS)
        disabled = set(raw.get("disabled_checks") or [])
        checks = tuple(name for name in order if name not in disabled)
        return cls(
            coverage_min=_fraction(raw.get("coverage_min"), default.coverage_min),
            mechanic_majority=_fraction(
                raw.get("mechanic_majority"), default.mechanic_majority
            ),
            out_of_stock_max=_fraction(
                raw.get("out_of_stock_max"), default.out_of_stock_max
            ),
            display_absent=tuple(
                str(item).lower()
                for item in raw.get("display_absent_phrases") or DISPLAY_ABSENT
            ),
            price_absent=tuple(
                str(item).lower()
                for item in raw.get("price_absent_phrases") or PRICE_ABSENT
            ),
            out_of_stock_noted=tuple(
                str(item).lower()
                for item in raw.get("out_of_stock_phrases") or OUT_OF_STOCK_NOTED
            ),
            injection_patterns=tuple(
                str(item)
                for item in raw.get("injection_patterns") or INJECTION_PATTERNS
            ),
            checks=checks,
            notes_cancel_checkbox=bool(raw.get("notes_cancel_checkbox", True)),
        )

    def as_mapping(self) -> dict[str, Any]:
        return {
            "coverage_min": str(self.coverage_min),
            "mechanic_majority": str(self.mechanic_majority),
            "out_of_stock_max": str(self.out_of_stock_max),
            "display_absent_phrases": list(self.display_absent),
            "price_absent_phrases": list(self.price_absent),
            "out_of_stock_phrases": list(self.out_of_stock_noted),
            "injection_patterns": list(self.injection_patterns),
            "check_order": list(self.checks),
            "notes_cancel_checkbox": self.notes_cancel_checkbox,
        }

    @property
    def version(self) -> str:
        """Short hash of the rules, stamped on every run and every chat answer."""

        text = json.dumps(self.as_mapping(), sort_keys=True)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


DEFAULT = RuleSet()


def under(count: int, ratio: Fraction, total: int) -> bool:
    """count < ratio * total, exactly."""

    return count * ratio.denominator < ratio.numerator * total


def over(count: int, ratio: Fraction, total: int) -> bool:
    """count > ratio * total, exactly."""

    return count * ratio.denominator > ratio.numerator * total
