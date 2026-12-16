"""Agentic method selection: which deductions the rules can match, and which need a model.

Every line is read three ways, for free: literal (codes exactly as printed),
normalized (codes in any spelling; the binding rule) and fuzzy (garbled codes,
agreement numbers, serials; shelfguard/fuzzy.py). How far they agree, and what the
text tries to name, gives the line's free answer and a confidence from 0 to 1:

  1.00  the code is printed as a code, and all three readings agree        rules
  0.95  the code is split or glued; normalized and fuzzy agree             rules
  0.90  it names a code this retailer does not have: no agreement          rules (binding rule 2)
  0.80  it names nothing; one deal, or none, fits the stores and month     rules (binding rule 4)
  0.70  a garbled code the rule cannot read, that fuzzy reads surely
        and whose deal covers the cited stores and month, or that it
        spells exactly once spaces are gone while no deal fits             fuzzy
  0.50  a steering sentence was removed, or several deals fit              rules (tie-break)
  0.45  the rule and fuzzy read different deals                            rules
  0.25  a garbled name fuzzy is not sure of, or that the stores contradict;
        or a code the rule rejects that fuzzy reads as this retailer's     model
  0.10  the text names something (a code fragment, a number) and no
        reading finds a deal                                               model

A line under the threshold (matching.llm_threshold, 0.30 by default: the lowest
third) is one no free method can be trusted with. Only those lines may go to a
model, and only with approval, because that is where cost comes in. Without
approval the free answer stands and the line is listed with the estimated cost.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass

from shelfguard.fuzzy import fuzzy_match
from shelfguard.llm_match import SYSTEM, catalog_line, deduction_line
from shelfguard.matching import extract_codes, match_one
from shelfguard.models import AgreementView, Deduction
from shelfguard.notes import strip_injection
from shelfguard.ruleset import DEFAULT, RuleSet

DEFAULT_THRESHOLD = 0.30


@dataclass(frozen=True)
class Route:
    deduction_id: str
    retailer_id: str
    reference_text: str
    literal: list[str]
    normalized: list[str]
    fuzzy: list[str]
    answer: list[str]
    answered_by: str  # rules | fuzzy (free) | model (needs approval)
    confidence: float
    reason: str
    evidence: str
    needs_model: bool

    def as_row(self) -> dict[str, object]:
        row = asdict(self)
        for key in ("literal", "normalized", "fuzzy", "answer"):
            row[key] = "|".join(row[key])
        return row


def assess(
    deduction: Deduction,
    agreements: Sequence[AgreementView],
    *,
    threshold: float = DEFAULT_THRESHOLD,
    guard: bool = True,
    ruleset: RuleSet = DEFAULT,
) -> Route:
    """Read one line three ways; give its free answer and how sure it is."""

    listed = list(agreements)
    raw = deduction.reference_text or ""
    text, steered = strip_injection(raw, ruleset) if guard else (raw, False)
    literal = match_one(
        deduction, listed, method="literal", guard=guard, ruleset=ruleset
    )
    normalized = match_one(
        deduction, listed, method="normalized", guard=guard, ruleset=ruleset
    )
    fuzzy = fuzzy_match(deduction, text, listed)
    ids, promos = extract_codes(text, flex=True)
    names_code = bool(ids or promos)
    same = set(normalized) == set(fuzzy.agreement_ids)
    # Fuzzy is trusted for free when it is sure and the stores and month agree, or
    # when it spells the code exactly once spaces are gone (0.9: "A 0 7 1") and no
    # deal fits the stores and month, so nothing competes with what it read.
    fuzzy_sure = bool(fuzzy.agreement_ids) and (
        (fuzzy.confidence >= 0.85 and set(fuzzy.agreement_ids) <= set(fuzzy.fits))
        or (fuzzy.confidence >= 0.9 and not fuzzy.fits)
    )
    answer, by = normalized, "rules"

    if names_code and normalized:
        if same and set(literal) == set(normalized):
            confidence, reason = (
                1.0,
                "the code is printed as a code; all readings agree",
            )
        elif same:
            confidence, reason = (
                0.95,
                "the code is split or glued; normalized and fuzzy agree",
            )
        else:
            confidence, reason = (
                0.45,
                "the rule and fuzzy read different deals from the same text",
            )
    elif names_code:
        if fuzzy.agreement_ids and fuzzy.confidence >= 0.95:
            confidence, reason = (
                0.25,
                "it names a code the rule rejects, but fuzzy reads a deal of this retailer",
            )
        else:
            confidence, reason = (
                0.9,
                "it names a code this retailer does not have: no agreement",
            )
    elif fuzzy.names_something and fuzzy.readings:
        if fuzzy_sure:
            answer, by = fuzzy.agreement_ids, "fuzzy"
            confidence, reason = (
                0.7,
                "a garbled code the rule cannot read; fuzzy reads it surely",
            )
        else:
            confidence, reason = (
                0.25,
                "the text names a deal no free method reads surely (garbled code, number or serial)",
            )
    elif fuzzy.names_something:
        confidence, reason = (
            0.1,
            "the text names something (a code fragment or number) and no reading finds a deal",
        )
    elif normalized:
        confidence, reason = (
            (0.8, "it names nothing; one deal fits the stores and month")
            if len(fuzzy.fits) == 1
            else (
                0.5,
                "it names nothing; several deals fit, the rule took the smallest",
            )
        )
    else:
        confidence, reason = (
            0.8,
            "it names nothing and no deal fits the stores and month: no agreement",
        )
    if steered:
        confidence = min(confidence, 0.5)
        reason = f"steering sentence removed; {reason}"
    needs_model = confidence < threshold
    return Route(
        deduction_id=deduction.deduction_id,
        retailer_id=deduction.retailer_id,
        reference_text=raw,
        literal=literal,
        normalized=normalized,
        fuzzy=fuzzy.agreement_ids,
        answer=answer,
        answered_by="model" if needs_model else by,
        confidence=round(confidence, 2),
        reason=reason,
        evidence=fuzzy.evidence,
        needs_model=needs_model,
    )


def route_all(
    deductions: Sequence[Deduction],
    agreements: Sequence[AgreementView],
    *,
    threshold: float = DEFAULT_THRESHOLD,
    guard: bool = True,
    ruleset: RuleSet = DEFAULT,
) -> list[Route]:
    listed = list(agreements)
    return [
        assess(item, listed, threshold=threshold, guard=guard, ruleset=ruleset)
        for item in deductions
    ]


@dataclass(frozen=True)
class Estimate:
    """What asking the model about the uncertain lines would cost, before asking."""

    lines: int
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    priced: bool

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _tokens(text: str) -> int:
    # About four characters a token for English and codes; an estimate, not a bill.
    return max(1, len(text) // 4)


def estimate(
    routes: Sequence[Route],
    deductions: Sequence[Deduction],
    agreements: Sequence[AgreementView],
    *,
    batch_size: int = 10,
    price_in_per_mtok: float = 0.0,
    price_out_per_mtok: float = 0.0,
) -> Estimate:
    """Tokens and dollars for the model to match the lines under the threshold.

    It builds the same prompts llm_match would send (one per batch of a retailer's
    lines, with that retailer's agreements), counts them, and prices them.
    """

    wanted = {route.deduction_id for route in routes if route.needs_model}
    queue = [item for item in deductions if item.deduction_id in wanted]
    by_retailer: dict[str, list[AgreementView]] = {}
    for agreement in agreements:
        by_retailer.setdefault(agreement.retailer_id, []).append(agreement)
    grouped: dict[str, list[Deduction]] = {}
    for item in queue:
        grouped.setdefault(item.retailer_id, []).append(item)
    calls = input_tokens = output_tokens = 0
    size = max(1, batch_size)
    for retailer_id, lines in grouped.items():
        catalog = "\n".join(catalog_line(a) for a in by_retailer.get(retailer_id, []))
        for offset in range(0, len(lines), size):
            batch = lines[offset : offset + size]
            body = "\n".join(
                deduction_line(item, item.reference_text or "") for item in batch
            )
            calls += 1
            input_tokens += _tokens(SYSTEM) + _tokens(catalog) + _tokens(body) + 20
            output_tokens += 120 + 60 * len(batch)
    priced = bool(price_in_per_mtok or price_out_per_mtok)
    cost = (
        round(
            (input_tokens * price_in_per_mtok + output_tokens * price_out_per_mtok)
            / 1_000_000,
            6,
        )
        if priced
        else None
    )
    return Estimate(len(queue), calls, input_tokens, output_tokens, cost, priced)


def summary(routes: Sequence[Route]) -> dict[str, object]:
    """How sure the free answers are, in bands, who answered, and why lines need a model."""

    bands = {"sure (0.8 or more)": 0, "fair": 0, "needs the model": 0}
    for route in routes:
        if route.needs_model:
            bands["needs the model"] += 1
        elif route.confidence >= 0.8:
            bands["sure (0.8 or more)"] += 1
        else:
            bands["fair"] += 1
    answered: dict[str, int] = {}
    reasons: dict[str, int] = {}
    for route in routes:
        answered[route.answered_by] = answered.get(route.answered_by, 0) + 1
        if route.needs_model:
            reasons[route.reason] = reasons.get(route.reason, 0) + 1
    return {
        "lines": len(routes),
        "bands": bands,
        "answered_by": answered,
        "needs_model": sum(1 for route in routes if route.needs_model),
        "why": reasons,
    }
