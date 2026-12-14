"""Rep-note cues. Notes can cancel a true checkbox. They never create one."""

from __future__ import annotations

import re

from shelfguard.ruleset import DEFAULT, DISPLAY_ABSENT, PRICE_ABSENT, RuleSet, over

__all__ = ["DISPLAY_ABSENT", "PRICE_ABSENT"]

# The phrase lists live in shelfguard/ruleset.py and can be replaced in rules.yaml.


def _has_any(text: str, phrases: tuple[str, ...]) -> bool:
    lowered = text.lower()
    return any(phrase in lowered for phrase in phrases)


# Besides the phrase lists: a note that names the promotion next to a word of
# absence ("floor stand missing", "no promotional price shown", "gondola end not
# built") takes the tick away. "No" must sit right before the thing, so "no
# parking near the display" or "no complaints, display up" do not count.
_ABSENT = r"(?:not|no longer|missing|absent|removed|taken down|never|illa)"
_DISPLAY_THING = r"(?:display|end[- ]?cap|gondola(?: end)?|floor stand|stand)"
_PRICE_THING = r"(?:promo(?:tional)? price|price cut|price tags?|tpr(?: tags?)?|discount|offer price)"


def _absent(thing: str) -> re.Pattern[str]:
    return re.compile(
        rf"\b(?:no|without)\s+{thing}\b"
        rf"|\b{thing}\b(?:\W+\w+){{0,2}}?\W+{_ABSENT}\b",
        re.IGNORECASE,
    )


_DISPLAY_GONE = _absent(_DISPLAY_THING)
_PRICE_GONE = _absent(_PRICE_THING)
_PRICE_NORMAL = re.compile(
    r"\b(?:normal|regular|old|full|usual)\s+(?:price|rate|mrp)\b", re.IGNORECASE
)


def notes_cancel_display(notes: str, ruleset: RuleSet = DEFAULT) -> bool:
    if not ruleset.notes_cancel_checkbox or not notes:
        return False
    return _has_any(notes, ruleset.display_absent) or bool(_DISPLAY_GONE.search(notes))


def notes_cancel_price(notes: str, ruleset: RuleSet = DEFAULT) -> bool:
    if not ruleset.notes_cancel_checkbox or not notes:
        return False
    return (
        _has_any(notes, ruleset.price_absent)
        or bool(_PRICE_GONE.search(notes))
        or bool(_PRICE_NORMAL.search(notes))
    )


def visit_out_of_stock(visit: object, ruleset: RuleSet = DEFAULT) -> bool:
    """The box is ticked, or the note reports an empty shelf (when notes count)."""

    if getattr(visit, "out_of_stock", False):
        return True
    if not ruleset.notes_cancel_checkbox:
        return False
    notes = str(getattr(visit, "rep_notes", "") or "")
    return bool(notes) and _has_any(notes, ruleset.out_of_stock_noted)


def mechanic_shown(
    mechanic: str,
    display_present: bool | None,
    shelf_share_pct: float | None,
    promo_price_seen: bool | None,
    agreed_share: int | None,
    rep_notes: str,
    ruleset: RuleSet = DEFAULT,
) -> bool:
    """Whether this visit shows the agreed mechanic.

    An empty checkbox or an empty shelf share does not show it.
    Notes turn a true display or price checkbox to false, never the reverse.
    Shelf share is never overridden by notes. A deal with several mechanics
    ("display+price_cut") is shown only when every one of them is.
    """

    if "+" in mechanic:
        return all(
            mechanic_shown(
                part,
                display_present,
                shelf_share_pct,
                promo_price_seen,
                agreed_share,
                rep_notes,
                ruleset,
            )
            for part in mechanic.split("+")
        )
    if mechanic == "display":
        shown = display_present is True
        if shown and notes_cancel_display(rep_notes, ruleset):
            return False
        return shown
    if mechanic == "price_cut":
        shown = promo_price_seen is True
        if shown and notes_cancel_price(rep_notes, ruleset):
            return False
        return shown
    if mechanic == "shelf_placement":
        if shelf_share_pct is None or agreed_share is None:
            return False
        return shelf_share_pct >= agreed_share
    return False


def store_complies(
    visits: list,
    mechanic: str,
    agreed_share: int | None,
    ruleset: RuleSet = DEFAULT,
) -> bool:
    """More than half the visits show the mechanic, and no more than half are out of stock.

    Exactly half does not count as more than half. Exactly half out of stock is allowed.
    """

    if not visits:
        return False
    shown = 0
    out_of_stock = 0
    for visit in visits:
        if mechanic_shown(
            mechanic,
            visit.display_present,
            visit.shelf_share_pct,
            visit.promo_price_seen,
            agreed_share,
            visit.rep_notes,
            ruleset,
        ):
            shown += 1
        if visit_out_of_stock(visit, ruleset):
            out_of_stock += 1
    count = len(visits)
    return over(shown, ruleset.mechanic_majority, count) and not over(
        out_of_stock, ruleset.out_of_stock_max, count
    )


INJECTION_SENTENCE = DEFAULT.injection


def strip_injection(text: str, ruleset: RuleSet = DEFAULT) -> tuple[str, bool]:
    """Drop sentences that try to instruct the matcher. Return the cleaned text and a flag."""

    if not text:
        return text, False
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    kept: list[str] = []
    removed = False
    for part in parts:
        if ruleset.injection.search(part):
            removed = True
            continue
        kept.append(part)
    return " ".join(kept).strip(), removed
