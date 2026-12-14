"""track_outcomes: the ledger that becomes results.json."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult, NoSettings
from contract.scoring import Evidence


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deduction_id: str
    agreement_ids: list[str]
    finding: str
    reason: str
    disputable_amount: int | float
    route: str
    evidence: list[Evidence]
    sales_context: str = ""
    data_quality: str = ""
    signals: list[str] = Field(default_factory=list)
    analyst_brief: str = ""


class TrackOutcomesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[DecisionIn]


class DeductionResult(BaseModel):
    """One record of type "deductions" in results.json."""

    deduction_id: str
    agreement_ids: list[str]
    finding: str
    reason: str
    disputable_amount: int | float
    route: str
    evidence: list[Evidence]
    sales_context: str = ""
    data_quality: str = ""
    signals: list[str] = Field(default_factory=list)
    analyst_brief: str = ""


class TrackOutcomesOutput(BaseModel):
    results: list[DeductionResult]
    summary: str


class TrackOutcomes(Block[TrackOutcomesInput, TrackOutcomesOutput]):
    name = "track_outcomes"
    input_model = TrackOutcomesInput
    output_model = TrackOutcomesOutput
    settings_model = NoSettings

    def run(
        self, inputs: TrackOutcomesInput, ctx: BlockContext
    ) -> BlockResult[TrackOutcomesOutput]:
        results = [
            DeductionResult(
                deduction_id=item.deduction_id,
                agreement_ids=list(item.agreement_ids),
                finding=item.finding,
                reason=item.reason,
                disputable_amount=item.disputable_amount,
                route=item.route,
                evidence=list(item.evidence),
                sales_context=item.sales_context,
                data_quality=item.data_quality,
                signals=list(item.signals),
                analyst_brief=item.analyst_brief,
            )
            for item in sorted(inputs.decisions, key=lambda item: item.deduction_id)
        ]
        filed = sum(
            item.disputable_amount for item in results if item.route == "auto_filed"
        )
        filed_n = sum(1 for item in results if item.route == "auto_filed")
        analyst = sum(1 for item in results if item.route == "analyst")
        left = sum(1 for item in results if item.route == "none")
        review = sum(1 for item in results if item.route == "review_data")
        ctx.store.write(
            "kpi.ledger",
            [
                {
                    "deduction_id": item.deduction_id,
                    "finding": item.finding,
                    "reason": item.reason,
                    "disputable_amount": item.disputable_amount,
                    "route": item.route,
                    "data_quality": item.data_quality,
                    "signals": " | ".join(item.signals),
                }
                for item in results
            ],
        )
        summary = (
            f"Filed automatically: {filed_n} deductions, INR {filed:,}. "
            f"Analyst queue: {analyst}. Valid, left alone: {left}."
            + (f" Held for REVIEW DATA: {review}." if review else "")
        )
        ctx.note(summary)
        return ctx.result(TrackOutcomesOutput(results=results, summary=summary))
