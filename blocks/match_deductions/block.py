"""match_deductions: tie each messy note to the agreements it names.

normalized (default), literal and fuzzy are rules and cost nothing. cascade runs
the rule on every line and sends only the lines the rule is unsure of to the
model, in batches; llm sends every line (to measure the model alone). With no
model configured, llm and cascade fall back to normalized and say so.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from shelfguard.agreements import agreements_in_store
from shelfguard.csvdata import deductions_from_rows
from shelfguard.llm_match import llm_match, uncertain
from shelfguard.matching import match_all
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
    match_method: Literal["normalized", "literal", "fuzzy", "llm", "cascade"] = (
        "normalized"
    )
    guard_references: bool = True
    date_order: str = "DMY"
    injection_patterns: list[str] = Field(default_factory=list)
    llm_batch_size: int = Field(default=10, ge=1, le=50)
    llm_line_cap: int = Field(default=600, ge=0)
    llm_can_override: bool = False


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
        if method in ("llm", "cascade"):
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
