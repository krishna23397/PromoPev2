"""Finding rules, in the order the statement fixes. The first rule that applies wins.

The thresholds, phrase lists and the check order come from a `RuleSet`
(shelfguard/ruleset.py, usecase/rules.yaml). The default is the statement.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping

from shelfguard.models import AgreementView, Decision, Deduction, Evidence, Visit
from shelfguard.notes import store_complies
from shelfguard.ruleset import DEFAULT, RuleSet, under

REVIEW_DATA = "review_data"


def _route(finding: str, disputable: int | float, limit: int) -> str:
    if finding == "valid":
        return "none"
    if finding in ("no_agreement", "insufficient_evidence"):
        return "analyst"
    if finding in ("invalid", "partial"):
        return "auto_filed" if disputable <= limit else "analyst"
    return "analyst"


def _evidence(*items: Evidence) -> tuple[Evidence, ...]:
    seen: set[tuple[str, str]] = set()
    kept: list[Evidence] = []
    for item in items:
        key = (item.source, item.id)
        if key in seen:
            continue
        seen.add(key)
        kept.append(item)
    return tuple(kept)


def _agreement_evidence(agreements: list[AgreementView]) -> list[Evidence]:
    items: list[Evidence] = []
    for agreement in agreements:
        quote = agreement.quotes.get("promo_code") or agreement.quotes.get(
            "agreement_id"
        )
        items.append(Evidence("agreements", agreement.agreement_id, quote))
    return items


def _index_visits(visits: list[Visit]) -> dict[tuple[str, str], list[Visit]]:
    index: dict[tuple[str, str], list[Visit]] = defaultdict(list)
    for visit in visits:
        index[(visit.store_id, visit.day.strftime("%Y-%m"))].append(visit)
    return index


def _visits_by_store(
    agreement: AgreementView,
    month: str,
    index: dict[tuple[str, str], list[Visit]],
) -> dict[str, list[Visit]]:
    grouped: dict[str, list[Visit]] = defaultdict(list)
    for store_id in agreement.stores:
        for visit in index.get((store_id, month), []):
            grouped[store_id].append(visit)
    return grouped


def coverage_and_compliance(
    agreement: AgreementView,
    month: str,
    index: dict[tuple[str, str], list[Visit]],
    ruleset: RuleSet = DEFAULT,
) -> tuple[int, int, int, str | None]:
    """Return visited stores, complying stores, store count, and one non-complying visit id."""

    grouped = _visits_by_store(agreement, month, index)
    visited = [
        store_id for store_id in sorted(agreement.stores) if grouped.get(store_id)
    ]
    complying = [
        store_id
        for store_id in visited
        if store_complies(
            grouped[store_id], agreement.mechanic, agreement.shelf_share, ruleset
        )
    ]
    bad_visit: str | None = None
    for store_id in visited:
        if store_id in complying:
            continue
        if grouped[store_id]:
            bad_visit = grouped[store_id][0].visit_id
            break
    return len(visited), len(complying), len(agreement.stores), bad_visit


def below_threshold(complying: int, visited: int, threshold_pct: int) -> bool:
    if visited == 0:
        return False
    return complying * 100 < threshold_pct * visited


def insufficient_coverage(
    visited: int, store_count: int, ruleset: RuleSet = DEFAULT
) -> bool:
    if store_count == 0:
        return True
    return under(visited, ruleset.coverage_min, store_count)


class _Case:
    """One deduction while the checks run over it."""

    def __init__(
        self,
        deduction: Deduction,
        ids: tuple[str, ...],
        matched: list[AgreementView],
        limit: int,
    ) -> None:
        self.deduction = deduction
        self.ids = ids
        self.matched = matched
        self.limit = limit
        self.base = _agreement_evidence(matched)

    def decide(
        self,
        finding: str,
        reason: str,
        disputable: int | float,
        *extra: Evidence,
        cite_base: bool = True,
    ) -> Decision:
        evidence = _evidence(*self.base, *extra) if cite_base else _evidence(*extra)
        return Decision(
            deduction_id=self.deduction.deduction_id,
            agreement_ids=self.ids,
            finding=finding,
            reason=reason,
            disputable_amount=disputable,
            route=_route(finding, disputable, self.limit),
            evidence=evidence,
        )


Check = Callable[[_Case], Decision | None]


def decide_all(
    deductions: list[Deduction],
    matches: dict[str, list[str]],
    agreements: list[AgreementView],
    visits: list[Visit],
    limit: int,
    *,
    ruleset: RuleSet = DEFAULT,
    held: Mapping[str, str] | None = None,
) -> list[Decision]:
    """Decide every deduction. Earlier means an earlier date, then a lower id.

    `held` maps a deduction id to a data-quality reason. A held line keeps its
    finding and amount, and its route becomes REVIEW DATA, so nothing built on
    bad data is filed automatically. Pass nothing to allow every row.
    """

    by_id = {agreement.agreement_id: agreement for agreement in agreements}
    index = _index_visits(visits)
    visit_notes = {visit.visit_id: visit.rep_notes for visit in visits}
    ordered = sorted(deductions, key=lambda item: (item.day, item.deduction_id))
    seen: dict[tuple[frozenset[str], str], str] = {}
    decisions: dict[str, Decision] = {}

    def duplicate(case: _Case) -> Decision | None:
        key = (frozenset(case.ids), case.deduction.month)
        earlier_id = seen.get(key)
        if earlier_id is None:
            seen[key] = case.deduction.deduction_id
            return None
        return case.decide(
            "invalid",
            "duplicate",
            case.deduction.amount,
            Evidence(
                "deductions",
                earlier_id,
                f"Earlier deduction {earlier_id} for the same agreements and month",
            ),
        )

    def outside_dates(case: _Case) -> Decision | None:
        outside = [
            agreement
            for agreement in case.matched
            if not agreement.covers(
                case.deduction.period_start, case.deduction.period_end
            )
        ]
        if not outside:
            return None
        extra = [
            Evidence(
                "agreements",
                agreement.deciding("end"),
                agreement.quotes.get("end_date") or agreement.quotes.get("start_date"),
            )
            for agreement in outside
        ]
        return case.decide("invalid", "outside_dates", case.deduction.amount, *extra)

    def wrong_stores(case: _Case) -> Decision | None:
        covered: set[str] = set()
        for agreement in case.matched:
            covered |= set(agreement.stores)
        if not set(case.deduction.stores_cited) - covered:
            return None
        extra = [
            Evidence(
                "agreements",
                agreement.deciding("stores"),
                agreement.quotes.get("stores") or agreement.quotes.get("cluster"),
            )
            for agreement in case.matched
        ]
        return case.decide("invalid", "wrong_stores", case.deduction.amount, *extra)

    def insufficient_evidence(case: _Case) -> Decision | None:
        for agreement in case.matched:
            visited, _complying, store_count, _bad = coverage_and_compliance(
                agreement, case.deduction.month, index, ruleset
            )
            if insufficient_coverage(visited, store_count, ruleset):
                return case.decide("insufficient_evidence", "", 0)
        return None

    def below_compliance(case: _Case) -> Decision | None:
        for agreement in case.matched:
            visited, complying, _store_count, bad_visit = coverage_and_compliance(
                agreement, case.deduction.month, index, ruleset
            )
            if not below_threshold(complying, visited, agreement.threshold_pct):
                continue
            if bad_visit is None:
                # Rate can only be below threshold when a visited store failed.
                continue
            return case.decide(
                "invalid",
                "below_compliance",
                case.deduction.amount,
                Evidence(
                    "agreements",
                    agreement.deciding("threshold"),
                    agreement.quotes.get("compliance_threshold_pct"),
                ),
                Evidence(
                    "visits",
                    bad_visit,
                    visit_notes.get(bad_visit)
                    or "Visit did not show the agreed mechanic",
                ),
            )
        return None

    def over_fee(case: _Case) -> Decision | None:
        fee = sum(agreement.fee for agreement in case.matched)
        if case.deduction.amount <= fee:
            return None
        extra = [
            Evidence(
                "agreements",
                agreement.deciding("fee"),
                agreement.quotes.get("monthly_fee_inr"),
            )
            for agreement in case.matched
        ]
        return case.decide(
            "partial", "over_fee", round(case.deduction.amount - fee, 2), *extra
        )

    available: dict[str, Check] = {
        "duplicate": duplicate,
        "outside_dates": outside_dates,
        "wrong_stores": wrong_stores,
        "insufficient_evidence": insufficient_evidence,
        "below_compliance": below_compliance,
        "over_fee": over_fee,
    }
    checks = [available[name] for name in ruleset.checks]

    for deduction in ordered:
        ids = tuple(matches.get(deduction.deduction_id, []))
        matched = [by_id[agreement_id] for agreement_id in ids if agreement_id in by_id]
        # A match that names an agreement we could not parse is not a match.
        if len(matched) != len(ids):
            matched = []
            ids = ()
        case = _Case(deduction, ids, matched, limit)
        if not matched:
            decision: Decision | None = case.decide(
                "no_agreement", "", 0, cite_base=False
            )
        else:
            decision = None
            for check in checks:
                decision = check(case)
                if decision is not None:
                    break
            if decision is None:
                decision = case.decide("valid", "", 0)
        assert decision is not None
        if held and deduction.deduction_id in held:
            decision = _hold(decision, held[deduction.deduction_id])
        decisions[deduction.deduction_id] = decision

    return [decisions[deduction.deduction_id] for deduction in deductions]


def hold_incomplete(decision: Decision, agreement_id: str, missing: str) -> Decision:
    """The line names an agreement that lacks terms the checks need: a person reviews the data.

    Held whatever the quality gate says, because no finding can be computed.
    """

    return Decision(
        deduction_id=decision.deduction_id,
        agreement_ids=(),
        finding="insufficient_evidence",
        reason="",
        disputable_amount=0,
        route=REVIEW_DATA,
        evidence=(
            Evidence(
                "agreements",
                agreement_id,
                f"{agreement_id} is missing {missing}; it cannot be checked",
            ),
        ),
    )


def _hold(decision: Decision, why: str) -> Decision:
    return Decision(
        deduction_id=decision.deduction_id,
        agreement_ids=decision.agreement_ids,
        finding=decision.finding,
        reason=decision.reason,
        disputable_amount=decision.disputable_amount,
        route=REVIEW_DATA,
        evidence=_evidence(*decision.evidence, Evidence("data_quality", "gate", why)),
    )
