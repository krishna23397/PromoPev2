"""file_disputes: write an evidence pack, or leave the line for the analyst.

There is no approval step. A pack is filed on its own only when the finding is
invalid or partial and the disputable amount is within the limit from meta.json.
"""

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


class FileDisputesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[DecisionIn]


class FileDisputesOutput(BaseModel):
    filed: int
    analyst: int
    left_alone: int
    review_data: int = 0
    summary: str


def _pack(item: DecisionIn) -> str:
    lines = [
        f"# {item.deduction_id}",
        "",
        f"Finding: {item.finding}",
        f"Reason: {item.reason or item.finding}",
        f"Disputable amount: INR {item.disputable_amount}",
        f"Route: {item.route}",
        "",
    ]
    lines.append("## Evidence")
    for quote in item.evidence:
        text = quote.quote or ""
        lines.append(f"- {quote.source} {quote.id}: {text}".rstrip())
    if item.sales_context:
        lines += [
            "",
            "## Sales during the promotion (supporting, never deciding)",
            item.sales_context,
        ]
    if item.data_quality:
        lines += ["", "## Data quality", item.data_quality]
    if item.signals:
        lines += ["", "## Signals"] + [f"- {signal}" for signal in item.signals]
    if item.analyst_brief:
        lines += ["", "## Analyst brief", item.analyst_brief]
    return "\n".join(lines) + "\n"


class FileDisputes(Block[FileDisputesInput, FileDisputesOutput]):
    name = "file_disputes"
    input_model = FileDisputesInput
    output_model = FileDisputesOutput
    settings_model = NoSettings

    def run(
        self, inputs: FileDisputesInput, ctx: BlockContext
    ) -> BlockResult[FileDisputesOutput]:
        filed = analyst = left = review = 0
        for item in inputs.decisions:
            if item.route == "none":
                left += 1
                continue
            prefix = {"auto_filed": "dispute", "review_data": "review-data"}.get(
                item.route, "analyst"
            )
            name = f"{prefix}-{item.deduction_id}.md"
            if item.route == "auto_filed":
                filed += 1
            elif item.route == "review_data":
                review += 1
            else:
                analyst += 1
            ctx.decide(item.deduction_id, item.route, item.reason or item.finding)
            if ctx.outbox is None:
                continue
            ctx.outbox.write(name, _pack(item))
        if ctx.dry_run:
            ctx.note("dry run: evidence packs were recorded, not written")
        summary = f"Filed {filed}. Analyst queue {analyst}. Left alone {left}." + (
            f" Held for REVIEW DATA {review}." if review else ""
        )
        return ctx.result(
            FileDisputesOutput(
                filed=filed,
                analyst=analyst,
                left_alone=left,
                review_data=review,
                summary=summary,
            )
        )
