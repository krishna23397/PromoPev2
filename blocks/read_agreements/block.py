"""read_agreements: pull the terms, including amendments, out of the markdown."""

from __future__ import annotations

from pydantic import BaseModel

from contract.block import Block, BlockContext, BlockResult
from shelfguard.agreements import read_agreements, view_to_row
from shelfguard.llm_extract import model_extractor


class ReadAgreementsInput(BaseModel):
    """No inputs: the markdown is in the store."""


class ReadAgreementsOutput(BaseModel):
    agreements: int
    incomplete: int = 0
    summary: str


class ReadAgreementsSettings(BaseModel):
    date_order: str = "DMY"
    # With a model: ask it, only for an agreement the rules left incomplete,
    # to point at the lines that state the missing terms.
    model_reads_gaps: bool = True


class ReadAgreements(Block[ReadAgreementsInput, ReadAgreementsOutput]):
    name = "read_agreements"
    input_model = ReadAgreementsInput
    output_model = ReadAgreementsOutput
    settings_model = ReadAgreementsSettings

    def run(
        self, inputs: ReadAgreementsInput, ctx: BlockContext
    ) -> BlockResult[ReadAgreementsOutput]:
        stores = ctx.store.query(
            "SELECT store_id, retailer_id, cluster FROM raw.stores"
        )
        settings = ReadAgreementsSettings.model_validate(ctx.settings)
        extract = (
            model_extractor(ctx.model, settings.date_order, ctx.note)
            if ctx.model is not None and settings.model_reads_gaps
            else None
        )
        products = (
            ctx.store.query("SELECT * FROM raw.products")
            if "raw.products" in ctx.store.tables()
            else []
        )
        read = read_agreements(
            ctx.store.documents("agreements"),
            stores,
            settings.date_order,
            extract,
            products=products,
        )
        views = read.views
        rows = [view_to_row(view) for view in views]
        ctx.store.write("clean.agreements", rows)
        # Agreements missing a term the checks need: their lines go to REVIEW DATA.
        if read.incomplete:
            ctx.store.write(
                "clean.incomplete_agreements",
                [
                    {
                        "agreement_id": item.agreement_id,
                        "retailer_id": item.retailer_id,
                        "promo_code": item.promo_code,
                        "missing": "|".join(item.missing),
                    }
                    for item in read.incomplete.values()
                ],
            )
        ctx.note(
            f"read {len(views)} agreements after amendments; "
            f"{len(read.incomplete)} incomplete, held for REVIEW DATA"
            + (
                f"; model read missing terms of {', '.join(sorted(read.model_read))}"
                if read.model_read
                else ""
            )
        )
        return ctx.result(
            ReadAgreementsOutput(
                agreements=len(views),
                incomplete=len(read.incomplete),
                summary=f"{len(views)} agreements, amendments applied, "
                f"{len(read.incomplete)} incomplete",
            )
        )
