import json
from pathlib import Path

from contract.block import make_context
from contract.model import FakeModel
from contract.store import Store

from .block import CheckProof, CheckProofInput, MatchIn, QualityIssueIn

TERMS = """
# Agreement A001

## Terms
- agreement_id: A001
- retailer_id: R01
- promo_code: PC-1001
- mechanic: display
- start_date: 2026-01-01
- end_date: 2026-06-30
- monthly_fee_inr: 50000
- compliance_threshold_pct: 80
- stores: S001
- products: P001
"""


def _store(tmp_path: Path) -> Store:
    folder = tmp_path / "agreements"
    folder.mkdir()
    (folder / "A001.md").write_text(TERMS, encoding="utf-8")
    (tmp_path / "stores.csv").write_text(
        "store_id,retailer_id,region,cluster\nS001,R01,North,R01-NORTH-01\nS009,R01,North,R01-NORTH-01\n",
        encoding="utf-8",
    )
    (tmp_path / "deductions.csv").write_text(
        "deduction_id,retailer_id,invoice_id,date,period_start,period_end,amount,stores_cited,reference_text\n"
        'D001,R01,INV1,2026-01-08,2026-01-01,2026-01-31,50000,S009,"Trade deduction for A001"\n',
        encoding="utf-8",
    )
    (tmp_path / "visits.csv").write_text(
        "visit_id,store_id,date,display_present,shelf_share_pct,promo_price_seen,out_of_stock,rep_notes\n"
        "V000001,S001,2026-01-04,true,30,false,false,\n",
        encoding="utf-8",
    )
    (tmp_path / "meta.json").write_text(
        '{"statement": 3, "seed": 1, "as_of_date": "2026-12-31", "params": {"auto_file_limit_inr": 200000}}\n',
        encoding="utf-8",
    )
    store = Store()
    store.load_dir(tmp_path)
    return store


def test_a_store_off_the_agreement_is_invalid(tmp_path: Path) -> None:
    ctx = make_context(store=_store(tmp_path), settings={"method": "rules"})
    out = (
        CheckProof()
        .run(
            CheckProofInput(
                matches=[MatchIn(deduction_id="D001", agreement_ids=["A001"])]
            ),
            ctx,
        )
        .output
    )
    assert out.decisions[0].finding == "invalid"
    assert out.decisions[0].reason == "wrong_stores"
    assert out.decisions[0].route == "auto_filed"
    assert out.agent_checks == 0


def test_agent_investigates_a_line_for_a_person_and_the_rule_stands(
    tmp_path: Path,
) -> None:
    script = [
        json.dumps(
            {
                "thought": "check the deal",
                "tool": "get_agreement",
                "args": {"agreement_id": "A001"},
            }
        ),
        json.dumps(
            {
                "thought": "",
                "tool": "final_answer",
                "args": {
                    "agrees_with_rule": False,
                    "suggested_finding": "valid",
                    "brief": "S009 is not on A001.",
                    "next_action": "Ask the retailer for the right deal.",
                },
            }
        ),
    ]
    ctx = make_context(
        store=_store(tmp_path),
        model=FakeModel(script),
        settings={
            "method": "agent",
            "agent_case_cap": 1,
            "agent_step_cap": 3,
            "auto_file_limit_inr": 10_000,
        },
    )
    out = (
        CheckProof()
        .run(
            CheckProofInput(
                matches=[MatchIn(deduction_id="D001", agreement_ids=["A001"])]
            ),
            ctx,
        )
        .output
    )
    decision = out.decisions[0]
    assert decision.reason == "wrong_stores"
    assert decision.route == "analyst"
    assert out.agent_checks == 1
    assert "S009 is not on A001" in decision.analyst_brief
    assert "get_agreement" in decision.analyst_brief
    assert any(signal.startswith("agent_disagrees") for signal in decision.signals)


def test_without_a_model_the_brief_comes_from_the_rule_trace(tmp_path: Path) -> None:
    ctx = make_context(
        store=_store(tmp_path),
        settings={"method": "agent", "auto_file_limit_inr": 10_000},
    )
    out = (
        CheckProof()
        .run(
            CheckProofInput(
                matches=[MatchIn(deduction_id="D001", agreement_ids=["A001"])]
            ),
            ctx,
        )
        .output
    )
    assert out.agent_checks == 0
    assert out.decisions[0].analyst_brief.startswith("D001: invalid (wrong_stores)")


def _issue(kind: str = "agreement_prose_conflict") -> QualityIssueIn:
    return QualityIssueIn(
        file="agreements/A001.md",
        kind=kind,
        severity="error",
        detail="prose fee 75000 vs terms 50000",
        agreement_ids="A001",
    )


def test_gate_off_allows_the_line_and_notes_the_issue(tmp_path: Path) -> None:
    ctx = make_context(store=_store(tmp_path), settings={"method": "rules"})
    out = (
        CheckProof()
        .run(
            CheckProofInput(
                matches=[MatchIn(deduction_id="D001", agreement_ids=["A001"])],
                quality_issues=[_issue()],
            ),
            ctx,
        )
        .output
    )
    assert out.decisions[0].route == "auto_filed"
    assert "agreement_prose_conflict" in out.decisions[0].data_quality


def test_gate_on_holds_the_line_for_review_data(tmp_path: Path) -> None:
    ctx = make_context(
        store=_store(tmp_path),
        settings={"method": "rules", "data_quality_gate": True},
    )
    out = (
        CheckProof()
        .run(
            CheckProofInput(
                matches=[MatchIn(deduction_id="D001", agreement_ids=["A001"])],
                quality_issues=[_issue()],
            ),
            ctx,
        )
        .output
    )
    decision = out.decisions[0]
    assert decision.route == "review_data"
    assert decision.finding == "invalid"
    assert any(item.source == "data_quality" for item in decision.evidence)


def test_rules_setting_changes_a_threshold(tmp_path: Path) -> None:
    # With S009 off the deal the line is wrong_stores; switch that check off and
    # the one visited shop of one decides: coverage 1/1 passes, compliance passes.
    ctx = make_context(
        store=_store(tmp_path),
        settings={"method": "rules", "rules": {"disabled_checks": ["wrong_stores"]}},
    )
    out = (
        CheckProof()
        .run(
            CheckProofInput(
                matches=[MatchIn(deduction_id="D001", agreement_ids=["A001"])]
            ),
            ctx,
        )
        .output
    )
    assert out.decisions[0].finding == "valid"


def test_a_limit_setting_overrides_meta(tmp_path: Path) -> None:
    ctx = make_context(
        store=_store(tmp_path),
        settings={"method": "rules", "auto_file_limit_inr": 10_000},
    )
    out = (
        CheckProof()
        .run(
            CheckProofInput(
                matches=[MatchIn(deduction_id="D001", agreement_ids=["A001"])]
            ),
            ctx,
        )
        .output
    )
    assert out.decisions[0].reason == "wrong_stores"
    assert out.decisions[0].route == "analyst"


def test_the_agent_can_walk_the_links_graph() -> None:
    from blocks.check_proof.block import Toolbox, _LinkArgs
    from shelfguard.ruleset import DEFAULT

    links = [
        {"source": "S0007", "target": "R001", "type": "belongs_to"},
        {"source": "A002", "target": "S0007", "type": "covers_store"},
        {"source": "A009", "target": "S0007", "type": "covers_store"},
    ]
    box = Toolbox([], [], [], [], {}, [], DEFAULT, links)
    assert "get_links" in [tool.name for tool in box.tools()]
    shop = box.get_links(_LinkArgs(entity_id="s0007"))
    assert "belongs_to: R001" in shop and "A002, A009" in shop
    assert box.get_links(_LinkArgs(entity_id="S9999")).startswith("no links")
