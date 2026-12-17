"""The desk API's /api/pipeline: what the Studio canvas draws and runs.

The canvas's ShelfGuard flow is usecase/usecase.yaml, step for step, so these tests
pin the description it reads to the real chain: every step and block in order, the
data each step waits for, and settings as the next run uses them.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _server() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "desk_server", ROOT / "demo" / "server.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _pipeline() -> dict[str, Any]:
    result: dict[str, Any] = _server().pipeline_spec()
    return result


def test_steps_follow_usecase_yaml() -> None:
    usecase = yaml.safe_load(
        (ROOT / "usecase" / "usecase.yaml").read_text(encoding="utf-8")
    )
    expected = [(s["id"], s["block"]) for s in usecase["steps"] if "block" in s]
    got = [(s["id"], s["block"]) for s in _pipeline()["steps"]]
    assert got == expected


def test_dependencies_are_the_data_each_step_waits_for() -> None:
    after = {
        s["id"]: sorted(a["step"] for a in s["after"]) for s in _pipeline()["steps"]
    }
    assert after == {
        "sources": [],
        "agreements": [],
        "quality": [],
        "links": ["agreements"],
        "kpis": ["agreements"],
        # Both read the agreements table read_agreements wrote (one source of terms);
        # the agent reads the links graph.
        "matched": ["agreements"],
        "proof": ["agreements", "kpis", "links", "matched", "quality"],
        "filed": ["proof"],
        "outcomes": ["proof"],
    }


def test_settings_layer_usecase_over_manifest() -> None:
    steps = {s["id"]: s for s in _pipeline()["steps"]}
    assert steps["proof"]["settings"]["agent_case_cap"] == 12
    assert steps["matched"]["settings"]["match_method"] == "normalized"
    for step in steps.values():
        assert step["files"]["test"] == f"blocks/{step['block']}/test_block.py"
        assert (ROOT / step["files"]["test"]).exists()


def test_a_data_error_says_what_went_wrong(tmp_path: Path) -> None:
    server = _server()
    (tmp_path / "deductions.csv").write_text(
        "deduction_id,amount\nD0001,91883.07\n", encoding="utf-8"
    )
    message = server.load_error(
        ValueError("invalid literal for int() with base 10: '91883.07'"),
        tmp_path,
        tmp_path / "results.json",
    )
    assert "91883.07" in message and "being rewritten" not in message
    missing = server.load_error(KeyError("deduction_id"), tmp_path, tmp_path / "r.json")
    assert "deduction_id" in missing and "SCHEMA.md" in missing


def test_the_kpis_add_up(tmp_path: Path) -> None:
    from pathlib import Path

    from shelfguard.kpis import kpi_report

    data = Path(__file__).resolve().parents[1] / "data" / "out"
    if not (data / "deductions.csv").exists():
        import pytest

        pytest.skip("no data/out")
    report = kpi_report(data, tmp_path / "no_results.json")
    head = report["headline"]
    assert head["lines"] == sum(r["lines"] for r in report["retailers"])
    assert head["deals"] == len(report["deals"])
    assert head["deals_with_lift"] == sum(
        1 for d in report["deals"] if d["lift_pct"] is not None
    )
    assert not report["scored"] and head["filed_inr"] == 0


def test_the_desk_reads_env_without_overriding(
    tmp_path: Path, monkeypatch: Any
) -> None:
    server = _server()
    env = tmp_path / ".env"
    env.write_text(
        '# a comment\nexport SG_TEST_A=one\nSG_TEST_B="two words"\nSG_TEST_C=three # note\nSG_TEST_SET=new\nnot a line\n',
        encoding="utf-8",
    )
    for key in ("SG_TEST_A", "SG_TEST_B", "SG_TEST_C"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("SG_TEST_SET", "kept")
    added = server.load_env_file(env)
    import os

    assert sorted(added) == ["SG_TEST_A", "SG_TEST_B", "SG_TEST_C"]
    assert (
        os.environ["SG_TEST_A"],
        os.environ["SG_TEST_B"],
        os.environ["SG_TEST_C"],
    ) == ("one", "two words", "three")
    assert os.environ["SG_TEST_SET"] == "kept"
    assert server.load_env_file(tmp_path / "missing.env") == []
