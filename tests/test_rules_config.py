"""Changing a rule from the desk: an emptied box means "not set", never 0."""

from __future__ import annotations

from pathlib import Path

import pytest

from shelfguard.rules_config import load_rules, set_rule


@pytest.mark.parametrize("empty", ["", "  ", None, "null"])
def test_an_empty_filing_limit_is_unset_not_zero(tmp_path: Path, empty: object) -> None:
    set_rule("auto_file_limit_inr", "3000", tmp_path)
    assert load_rules(tmp_path)["auto_file_limit_inr"] == 3000
    set_rule("auto_file_limit_inr", empty, tmp_path)
    # None falls back to the data's own limit (INR 2,00,000); 0 would file nothing.
    assert load_rules(tmp_path)["auto_file_limit_inr"] is None


def test_zero_is_still_a_limit_when_typed(tmp_path: Path) -> None:
    set_rule("auto_file_limit_inr", "0", tmp_path)
    assert load_rules(tmp_path)["auto_file_limit_inr"] == 0


def test_a_rule_that_must_have_a_value_refuses_empty(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="cannot be empty"):
        set_rule("matching.llm_batch_size", "", tmp_path)
