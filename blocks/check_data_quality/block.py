"""check_data_quality: every table and agreement checked against the schema.

Each issue names the file, the line or document, the kind, its severity and its
real-world impact. Nothing is dropped. check_proof decides what an issue does:
with the gate off every row is allowed; with it on, a deduction that rests on a
held issue goes to REVIEW DATA instead of being filed.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from pydantic import BaseModel, Field

from contract.block import Block, BlockContext, BlockResult
from shelfguard.quality import KINDS, Tables, scan_tables, suspect_sales_sql
from shelfguard.rules_config import REQUIRED_AGREEMENT_FIELDS


class CheckDataQualityInput(BaseModel):
    """No inputs. The rows are in the store."""


class QualityIssue(BaseModel):
    file: str
    line: int | None = None
    id: str = ""
    kind: str
    severity: str
    detail: str
    impact: str
    agreement_ids: str = ""
    store_id: str = ""
    month: str = ""
    route: str = ""


class CheckDataQualityOutput(BaseModel):
    issues: list[QualityIssue]
    errors: int
    warnings: int
    infos: int
    summary: str


class CheckDataQualitySettings(BaseModel):
    required_agreement_fields: list[str] = Field(
        default_factory=lambda: list(REQUIRED_AGREEMENT_FIELDS)
    )
    required_amendment_fields: list[str] = Field(
        default_factory=lambda: ["agreement_id"]
    )
    disabled_checks: list[str] = Field(default_factory=list)
    date_order: str = "DMY"


def _rows(ctx: BlockContext, table: str) -> list[dict[str, Any]]:
    if table not in ctx.store.tables():
        return []
    return ctx.store.query(f"SELECT * FROM {table}")


class CheckDataQuality(Block[CheckDataQualityInput, CheckDataQualityOutput]):
    name = "check_data_quality"
    input_model = CheckDataQualityInput
    output_model = CheckDataQualityOutput
    settings_model = CheckDataQualitySettings

    def run(
        self, inputs: CheckDataQualityInput, ctx: BlockContext
    ) -> BlockResult[CheckDataQualityOutput]:
        settings = CheckDataQualitySettings.model_validate(ctx.settings)
        unknown = [name for name in settings.disabled_checks if name not in KINDS]
        if unknown:
            raise ValueError(f"unknown data-quality checks {unknown}")
        as_of = None
        raw_as_of = ctx.store.meta.get("as_of_date")
        if raw_as_of:
            as_of = dt.date.fromisoformat(str(raw_as_of)[:10])
        tables = Tables(
            stores=_rows(ctx, "raw.stores"),
            products=_rows(ctx, "raw.products"),
            visits=_rows(ctx, "raw.visits"),
            sales=ctx.store.query(
                suspect_sales_sql("raw.sales_weekly", "raw.stores", "raw.products")
            ),
            deductions=_rows(ctx, "raw.deductions"),
            documents=ctx.store.documents("agreements"),
            as_of=as_of,
        )
        found = scan_tables(
            tables,
            required_agreement_fields=settings.required_agreement_fields,
            required_amendment_fields=settings.required_amendment_fields,
            disabled=settings.disabled_checks,
            date_order=settings.date_order,
        )
        issues = [QualityIssue(**issue.as_dict()) for issue in found]
        if issues:
            ctx.store.write(
                "clean.quality_issues", [issue.model_dump() for issue in issues]
            )
        counts = {
            level: sum(1 for issue in issues if issue.severity == level)
            for level in ("error", "warn", "info")
        }
        summary = (
            f"{counts['error']} errors, {counts['warn']} warnings, "
            f"{counts['info']} notes across {len({issue.file for issue in issues})} files"
        )
        ctx.note(summary)
        return ctx.result(
            CheckDataQualityOutput(
                issues=issues,
                errors=counts["error"],
                warnings=counts["warn"],
                infos=counts["info"],
                summary=summary,
            )
        )
