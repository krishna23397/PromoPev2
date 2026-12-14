"""Match a deduction to the agreements its reference names, or by stores and dates."""

from __future__ import annotations

import re
from collections.abc import Mapping

from shelfguard.agreements import Incomplete
from shelfguard.models import AgreementView, Deduction
from shelfguard.notes import strip_injection
from shelfguard.ruleset import DEFAULT, RuleSet

# Agreement ids are A + 3 or 4 digits. Promo codes are either the first
# generator's PC-1234 or the brand form NV-R001-25-0966 (brand, retailer, year,
# serial). Flex forms allow spaces, hyphens or nothing between the parts and any
# case, because messy references split or glue the token ("nv r001 25 0966",
# "NVR001250966", "A-012"). Literal forms take the token only as printed.
_ID_FLEX = re.compile(r"(?<![A-Z0-9])A[\s-]?(\d{3,4})(?!\d)", re.IGNORECASE)
_ID_LITERAL = re.compile(r"(?<![A-Z0-9])A(\d{3,4})(?!\d)")
_PROMO_FLEX = re.compile(
    r"(?<![A-Z0-9])(?:PC[\s-]?(?P<pc>\d{4})"
    r"|(?P<brand>[A-Z]{2})[\s-]?R[\s-]?(?P<r>\d{2,4})[\s-]?(?P<y>\d{2})[\s-]?(?P<n>\d{4}))(?!\d)",
    re.IGNORECASE,
)
_PROMO_LITERAL = re.compile(
    r"(?<![A-Z0-9])(?:PC-(?P<pc>\d{4})"
    r"|(?P<brand>[A-Z]{2})-R(?P<r>\d{2,4})-(?P<y>\d{2})-(?P<n>\d{4}))(?!\d)"
)


def _canon_id(digits: str) -> str:
    return f"A{int(digits):03d}"


def _canon_promo(match: re.Match[str]) -> str:
    if match.group("pc"):
        return f"PC-{int(match.group('pc')):04d}"
    return (
        f"{match.group('brand').upper()}-R{match.group('r')}"
        f"-{match.group('y')}-{match.group('n')}"
    )


def id_number(agreement_id: str) -> int:
    """A012 and A0012 are the same agreement."""

    return int(re.sub(r"\D", "", agreement_id) or -1)


def extract_codes(text: str, *, flex: bool) -> tuple[list[str], list[str]]:
    """Return agreement ids and promo codes in the order they appear."""

    if not text:
        return [], []
    found: list[tuple[int, str, str]] = []
    id_re = _ID_FLEX if flex else _ID_LITERAL
    promo_re = _PROMO_FLEX if flex else _PROMO_LITERAL
    promo_spans: list[tuple[int, int]] = []
    for match in promo_re.finditer(text):
        promo_spans.append(match.span())
        found.append((match.start(), "promo", _canon_promo(match)))
    for match in id_re.finditer(text):
        if any(a <= match.start() < b for a, b in promo_spans):
            continue
        found.append((match.start(), "id", _canon_id(match.group(1))))
    found.sort(key=lambda item: item[0])
    ids: list[str] = []
    promos: list[str] = []
    for _, kind, value in found:
        if kind == "id" and value not in ids:
            ids.append(value)
        elif kind == "promo" and value not in promos:
            promos.append(value)
    return ids, promos


def names_incomplete(
    deduction: Deduction, incomplete: Mapping[str, Incomplete]
) -> Incomplete | None:
    """The incomplete agreement of this retailer the reference names, by id or promo code."""

    if not incomplete:
        return None
    ids, promos = extract_codes(deduction.reference_text or "", flex=True)
    numbers = {id_number(agreement_id) for agreement_id in ids}
    for item in incomplete.values():
        if item.retailer_id and item.retailer_id != deduction.retailer_id:
            continue
        if id_number(item.agreement_id) in numbers or (
            item.promo_code and item.promo_code in promos
        ):
            return item
    return None


def structural_candidates(
    deduction: Deduction,
    agreements: list[AgreementView],
) -> list[AgreementView]:
    """Agreements of this retailer whose effective stores cover every cited store and whose dates cover the month."""

    if not deduction.stores_cited:
        return []
    cited = set(deduction.stores_cited)
    found: list[AgreementView] = []
    for agreement in agreements:
        if agreement.retailer_id != deduction.retailer_id:
            continue
        if not agreement.covers(deduction.period_start, deduction.period_end):
            continue
        if cited <= set(agreement.stores):
            found.append(agreement)
    found.sort(key=lambda agreement: (len(agreement.stores), agreement.agreement_id))
    return found


def match_one(
    deduction: Deduction,
    agreements: list[AgreementView],
    *,
    method: str = "normalized",
    guard: bool = True,
    ruleset: RuleSet = DEFAULT,
) -> list[str]:
    """Return the matched agreement ids.

    method:
      normalized — binding rule, separators in codes ignored (the chosen method)
      literal — the same rule, but only hyphenated / glued tokens count
      fuzzy — token overlap with the agreement text, not the binding rule
    """

    text = deduction.reference_text or ""
    if guard:
        text, _removed = strip_injection(text, ruleset)

    if method == "fuzzy":
        return _fuzzy(deduction, text, agreements)

    flex = method != "literal"
    named_ids, named_promos = extract_codes(text, flex=flex)
    by_id = {id_number(agreement.agreement_id): agreement for agreement in agreements}
    by_promo: dict[str, AgreementView] = {}
    for agreement in agreements:
        by_promo[agreement.promo_code] = agreement

    if named_ids or named_promos:
        resolved: list[AgreementView] = []
        seen: set[str] = set()
        unknown = False
        for agreement_id in named_ids:
            agreement = by_id.get(id_number(agreement_id))
            if agreement is None or agreement.retailer_id != deduction.retailer_id:
                unknown = True
                continue
            if agreement.agreement_id not in seen:
                resolved.append(agreement)
                seen.add(agreement.agreement_id)
        for promo in named_promos:
            agreement = by_promo.get(promo)
            if agreement is None or agreement.retailer_id != deduction.retailer_id:
                unknown = True
                continue
            if agreement.agreement_id not in seen:
                resolved.append(agreement)
                seen.add(agreement.agreement_id)
        # A named id or code this retailer does not have is no agreement,
        # even when another token in the same text does resolve.
        if unknown or not resolved:
            return []
        return [agreement.agreement_id for agreement in resolved]

    candidates = structural_candidates(deduction, agreements)
    if len(candidates) == 1:
        return [candidates[0].agreement_id]
    if len(candidates) > 1:
        # Agreed tie-break (data/SCHEMA.md): fewest stores, then lowest agreement id.
        return [candidates[0].agreement_id]
    return []


def _tokens(text: str) -> set[str]:
    return {
        token for token in re.split(r"[^A-Za-z0-9]+", text.upper()) if len(token) > 1
    }


def _fuzzy(
    deduction: Deduction,
    text: str,
    agreements: list[AgreementView],
) -> list[str]:
    """Score each of the retailer's agreements by token overlap and keep the top ones.

    This is the research baseline. It does not apply the binding structural rule,
    so a line that names two agreements often keeps only the higher-scoring one.
    """

    tokens = _tokens(text)
    if not tokens:
        return []
    ranked: list[tuple[float, str]] = []
    for agreement in agreements:
        if agreement.retailer_id != deduction.retailer_id:
            continue
        doc = " ".join(
            [
                agreement.agreement_id,
                agreement.promo_code,
                agreement.mechanic,
                " ".join(sorted(agreement.stores)),
                agreement.cluster or "",
            ]
        )
        doc_tokens = _tokens(doc)
        if not doc_tokens:
            continue
        overlap = len(tokens & doc_tokens)
        if overlap == 0:
            continue
        score = overlap / len(tokens)
        ranked.append((score, agreement.agreement_id))
    if not ranked:
        candidates = structural_candidates(deduction, agreements)
        return [candidates[0].agreement_id] if candidates else []
    ranked.sort(key=lambda item: (-item[0], item[1]))
    best_score, best_id = ranked[0]
    # Top one only. A line that names two promotions keeps whichever text
    # overlaps more, which is why this baseline loses those cases.
    if best_score < 0.12:
        candidates = structural_candidates(deduction, agreements)
        return [candidates[0].agreement_id] if candidates else []
    return [best_id]


def match_all(
    deductions: list[Deduction],
    agreements: list[AgreementView],
    *,
    method: str = "normalized",
    guard: bool = True,
    ruleset: RuleSet = DEFAULT,
) -> dict[str, list[str]]:
    return {
        deduction.deduction_id: match_one(
            deduction, agreements, method=method, guard=guard, ruleset=ruleset
        )
        for deduction in deductions
    }
