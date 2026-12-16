"""match_deductions: tie each messy note to the agreements it names.

normalized (default), literal, fuzzy and fuzzy_basic are rules and cost nothing.
cascade runs the rule on every line and sends only the lines the rule is unsure of
to the model, in batches; llm sends every line (to measure the model alone). With
no model configured, llm and cascade fall back to normalized and say so.

agentic reads every line three ways for free (literal, normalized, fuzzy), gives
each a confidence (shelfguard/match_router.py) and answers it with the method it
trusts. Only the lines under llm_threshold go to the model, and only when the
spend is approved (llm_approved) and the estimate is within llm_max_cost_usd.
Otherwise their free answer stands and clean.match_plan says what the model
would cost. Every line's routing is in clean.match_routing.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from shelfguard.agreements import agreements_in_store
from shelfguard.csvdata import deductions_from_rows
from shelfguard.llm_match import llm_match, uncertain
from shelfguard.match_router import estimate, route_all
from shelfguard.matching import match_all
from shelfguard.models import AgreementView, Deduction
from shelfguard.ruleset import RuleSet


class MatchDeductionsInput(BaseModel):
    """No inputs from earlier steps. The rows are in the store."""


class Match(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deduction_id: str
    agreement_ids: list[str]


class MatchDeductionsOutput(BaseModel):
    matches: list[Match]
    summary: str


class MatchDeductionsSettings(BaseModel):
    match_method: Literal[
        "normalized", "literal", "fuzzy", "fuzzy_basic", "agentic", "llm", "cascade"
    ] = "normalized"
    guard_references: bool = True
    date_order: str = "DMY"
    injection_patterns: list[str] = Field(default_factory=list)
    llm_batch_size: int = Field(default=10, ge=1, le=50)
    llm_line_cap: int = Field(default=600, ge=0)
    llm_can_override: bool = False
    llm_threshold: float = Field(default=0.3, ge=0, le=1)
    llm_approved: bool = False
    llm_max_cost_usd: float = Field(default=0.5, ge=0)


class MatchDeductions(Block[MatchDeductionsInput, MatchDeductionsOutput]):
    name = "match_deductions"
    input_model = MatchDeductionsInput
    output_model = MatchDeductionsOutput
    settings_model = MatchDeductionsSettings

    def run(
        self, inputs: MatchDeductionsInput, ctx: BlockContext
    ) -> BlockResult[MatchDeductionsOutput]:
        settings = MatchDeductionsSettings.model_validate(ctx.settings)
        agreements = agreements_in_store(ctx.store, settings.date_order).views
        deductions = deductions_from_rows(
            ctx.store.query("SELECT * FROM raw.deductions")
        )
        ruleset = RuleSet.from_mapping(
            {"injection_patterns": settings.injection_patterns}
            if settings.injection_patterns
            else {}
        )
        method = settings.match_method
        if method in ("llm", "cascade") and ctx.model is None:
            ctx.note(f"{method}: no model configured, matched with normalized instead")
            method = "normalized"
        review: list[dict[str, object]] = []
        if method == "agentic":
            found, review = self._agentic(
                deductions, agreements, settings, ruleset, ctx
            )
        elif method in ("llm", "cascade"):
            assert ctx.model is not None
            result = llm_match(
                deductions,
                agreements,
                ctx.model,
                method=method,
                batch_size=settings.llm_batch_size,
                line_cap=settings.llm_line_cap,
                guard=settings.guard_references,
                can_override=settings.llm_can_override,
                ruleset=ruleset,
            )
            found = result.matches
            rule = match_all(
                deductions,
                agreements,
                method="normalized",
                guard=settings.guard_references,
                ruleset=ruleset,
            )
            by_id = {item.deduction_id: item for item in deductions}
            for deduction_id in result.sent:
                model_ids = result.model_answers.get(deduction_id)
                review.append(
                    {
                        "deduction_id": deduction_id,
                        "why_sent": uncertain(
                            by_id[deduction_id], agreements, rule[deduction_id], ruleset
                        )
                        or "llm method",
                        "rule_ids": "|".join(rule[deduction_id]),
                        "model_ids": "|".join(model_ids)
                        if model_ids is not None
                        else "(no answer)",
                        "confidence": result.confidence.get(deduction_id),
                        "agrees": model_ids is not None
                        and set(model_ids) == set(rule[deduction_id]),
                        "used": "|".join(found[deduction_id]),
                    }
                )
            stats = result.stats
            ctx.note(
                f"{method}: {stats.lines_sent} lines to the model in {stats.calls} calls, "
                f"{sum(1 for row in review if not row['agrees'])} disagree with the rule"
            )
        else:
            found = match_all(
                deductions,
                agreements,
                method=method,
                guard=settings.guard_references,
                ruleset=ruleset,
            )
        matches = [
            Match(
                deduction_id=deduction.deduction_id,
                agreement_ids=found[deduction.deduction_id],
            )
            for deduction in deductions
        ]
        ctx.store.write(
            "clean.matches",
            [
                {
                    "deduction_id": match.deduction_id,
                    "agreement_ids": "|".join(match.agreement_ids),
                }
                for match in matches
            ],
        )
        if review:
            ctx.store.write("clean.match_review", review)
        named = sum(1 for match in matches if match.agreement_ids)
        ctx.note(f"matched {named} of {len(matches)} deductions")
        return ctx.result(
            MatchDeductionsOutput(
                matches=matches,
                summary=f"{named} of {len(matches)} deductions named an agreement",
            )
        )

    def _agentic(
        self,
        deductions: list[Deduction],
        agreements: list[AgreementView],
        settings: MatchDeductionsSettings,
        ruleset: RuleSet,
        ctx: BlockContext,
    ) -> tuple[dict[str, list[str]], list[dict[str, object]]]:
        """Free answers for every line; the model only for the unsure ones, if approved."""

        routes = route_all(
            deductions,
            agreements,
            threshold=settings.llm_threshold,
            guard=settings.guard_references,
            ruleset=ruleset,
        )
        found = {route.deduction_id: list(route.answer) for route in routes}
        needs = [route.deduction_id for route in routes if route.needs_model]
        model = ctx.model
        plan = estimate(
            routes,
            deductions,
            agreements,
            batch_size=settings.llm_batch_size,
            price_in_per_mtok=getattr(model, "price_in_per_mtok", 0.0) or 0.0,
            price_out_per_mtok=getattr(model, "price_out_per_mtok", 0.0) or 0.0,
        )
        cap = settings.llm_max_cost_usd
        over_cap = bool(cap and plan.cost_usd is not None and plan.cost_usd > cap)
        if not needs:
            status = "nothing to ask: every line has a free answer it can trust"
        elif model is None:
            status = "no model configured: the free answers stand"
        elif not settings.llm_approved:
            status = (
                "waiting for approval (matching.llm_approved): the free answers stand"
            )
        elif over_cap:
            status = (
                f"estimate ${plan.cost_usd:.4f} is over llm_max_cost_usd ${cap:.2f}: "
                "nothing sent, the free answers stand"
            )
        else:
            status = "approved: sent to the model"
        review: list[dict[str, object]] = []
        spent = 0.0
        if status.startswith("approved") and model is not None:
            result = llm_match(
                deductions,
                agreements,
                model,
                method="agentic",
                batch_size=settings.llm_batch_size,
                line_cap=settings.llm_line_cap,
                guard=settings.guard_references,
                ruleset=ruleset,
                only=needs,
                base=found,
            )
            spent = result.stats.cost_usd
            by_route = {route.deduction_id: route for route in routes}
            for deduction_id in result.sent:
                route = by_route[deduction_id]
                model_ids = result.model_answers.get(deduction_id)
                review.append(
                    {
                        "deduction_id": deduction_id,
                        "why_sent": route.reason,
                        "rule_ids": "|".join(route.answer),
                        "model_ids": "|".join(model_ids)
                        if model_ids is not None
                        else "(no answer)",
                        "confidence": result.confidence.get(deduction_id),
                        "agrees": model_ids is not None
                        and set(model_ids) == set(route.answer),
                        "used": "|".join(result.matches[deduction_id]),
                    }
                )
            found = result.matches
            if result.stats.errors:
                status += f" ({len(result.stats.errors)} calls failed; their lines kept the free answer)"
        used = {deduction_id: "|".join(ids) for deduction_id, ids in found.items()}
        rows = []
        for route in routes:
            row = route.as_row()
            row["used"] = used[route.deduction_id]
            row["answered_by"] = (
                "model"
                if any(item["deduction_id"] == route.deduction_id for item in review)
                else ("pending" if route.needs_model else route.answered_by)
            )
            rows.append(row)
        ctx.store.write("clean.match_routing", rows)
        reasons: dict[str, int] = {}
        for route in routes:
            if route.needs_model:
                reasons[route.reason] = reasons.get(route.reason, 0) + 1
        ctx.store.write(
            "clean.match_plan",
            [
                {
                    "lines": len(routes),
                    "threshold": settings.llm_threshold,
                    "needs_model": len(needs),
                    "answered_by_rules": sum(
                        1 for r in rows if r["answered_by"] == "rules"
                    ),
                    "answered_by_fuzzy": sum(
                        1 for r in rows if r["answered_by"] == "fuzzy"
                    ),
                    "answered_by_model": sum(
                        1 for r in rows if r["answered_by"] == "model"
                    ),
                    "pending": sum(1 for r in rows if r["answered_by"] == "pending"),
                    "estimate_calls": plan.calls,
                    "estimate_input_tokens": plan.input_tokens,
                    "estimate_output_tokens": plan.output_tokens,
                    "estimate_cost_usd": plan.cost_usd,
                    "approved": settings.llm_approved,
                    "max_cost_usd": cap,
                    "spent_usd": round(spent, 6),
                    "status": status,
                    "why": "; ".join(f"{n} {why}" for why, n in reasons.items()),
                }
            ],
        )
        cost = "unpriced" if plan.cost_usd is None else f"${plan.cost_usd:.4f}"
        ctx.note(
            f"agentic: {len(routes) - len(needs)} lines answered free, "
            f"{len(needs)} need the model (estimate {cost}); {status}"
        )
        return found, review
