"""Load usecase/rules.yaml, change one rule, and turn the rules into step settings.

    python -m shelfguard.rules_config show
    python -m shelfguard.rules_config set data_quality.gate true
    python -m shelfguard.rules_config set findings.coverage_min 2/3

Missing keys keep the defaults. A value is validated before it is written, so a
typo cannot leave the file in a state the run refuses.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

from shelfguard.ruleset import (
    CHECKS,
    DISPLAY_ABSENT,
    INJECTION_PATTERNS,
    OUT_OF_STOCK_NOTED,
    PRICE_ABSENT,
    RuleSet,
)
from shelfguard.standardize import DATE_ORDERS, DEFAULT_DATE_ORDER

MATCH_METHODS = (
    "literal",
    "normalized",
    "fuzzy",
    "fuzzy_basic",
    "agentic",
    "llm",
    "cascade",
)
SEVERITIES = ("error", "warn", "info")

REQUIRED_AGREEMENT_FIELDS = [
    "agreement_id",
    "retailer_id",
    "promo_code",
    "mechanic",
    "start_date",
    "end_date",
    "monthly_fee_inr",
    "compliance_threshold_pct",
    "stores",
]

DEFAULTS: dict[str, Any] = {
    "auto_file_limit_inr": None,
    "matching": {
        "method": "normalized",
        "guard_references": True,
        "llm_batch_size": 10,
        "llm_line_cap": 600,
        "llm_can_override": False,
        # agentic: lines whose free answer is less sure than this go to the model
        # (0.30 = the lowest third), and only when the spend is approved.
        "llm_threshold": 0.3,
        "llm_approved": False,
        # The most one agentic run may spend on the model (0 = no cap); over it,
        # nothing is sent and the free answers stand.
        "llm_max_cost_usd": 0.5,
    },
    "findings": {
        "check_order": list(CHECKS),
        "disabled_checks": [],
        "coverage_min": "1/2",
        "mechanic_majority": "1/2",
        "out_of_stock_max": "1/2",
        "notes_cancel_checkbox": True,
        "display_absent_phrases": list(DISPLAY_ABSENT),
        "price_absent_phrases": list(PRICE_ABSENT),
        "out_of_stock_phrases": list(OUT_OF_STOCK_NOTED),
        "injection_patterns": list(INJECTION_PATTERNS),
    },
    "data_quality": {
        "gate": False,
        "hold_severities": ["error"],
        "disabled_checks": [],
        "required_agreement_fields": list(REQUIRED_AGREEMENT_FIELDS),
        "required_amendment_fields": ["agreement_id"],
    },
    # How written agreements become canonical terms (shelfguard/standardize.py).
    "standardize": {"date_order": DEFAULT_DATE_ORDER},
    # Raw silo exports -> the standard folder (shelfguard/ingest.py), when needed: a
    # folder already in the standard skips it. The model maps a field only when the
    # free methods (exact, synonym, similar) cannot and its use is approved.
    "ingest": {
        "enabled": False,
        "min_similarity": 0.6,
        "use_model": False,
        "model_approved": False,
    },
    "agent": {"enabled": True, "case_cap": 12, "step_cap": 6},
    "chat": {
        "max_question_chars": 500,
        "history_turns": 6,
        "max_tool_calls": 4,
        "rows_to_model": 15,
        "cache_answers": True,
        "rag_top_k": 4,
        # Questions one chat may ask; then a cost receipt and a New chat (0 = no limit).
        "session_question_limit": 20,
        # Model dollars the assistant may spend; past either cap the rules answer, $0
        # (0 = no cap). The day and the month are the server's local calendar.
        "daily_budget_usd": 1.0,
        "monthly_budget_usd": 20.0,
        # Answer with the rule planner first when it is sure; the model only otherwise.
        "rules_first": True,
        # How sure: the length of the question's words that name one tool (10 = a phrase
        # such as "out of stock"; a lone "total" or "how much" goes to the model).
        "rules_first_min_score": 10,
        # Ready-made answers on the Playground's start screen, from the data, no model.
        "faq_count": 10,
    },
}

# Old flat keys from the first rules file, still accepted by `set`.
_ALIASES = {
    "data_quality_gate": "data_quality.gate",
    "match_method": "matching.method",
    "guard_references": "matching.guard_references",
    "llm_case_cap": "agent.case_cap",
    "llm_step_cap": "agent.step_cap",
    "required_agreement_fields": "data_quality.required_agreement_fields",
}


def root_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def rules_path(root: Path | None = None) -> Path:
    return (root or root_dir()) / "usecase" / "rules.yaml"


def _merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def _upgrade(raw: dict[str, Any]) -> dict[str, Any]:
    """Read a first-version flat file as the nested layout."""

    upgraded: dict[str, Any] = {}
    for key, value in raw.items():
        target = _ALIASES.get(key)
        if target is None:
            upgraded[key] = value
            continue
        section, name = target.split(".")
        upgraded.setdefault(section, {})[name] = value
    return upgraded


def load_rules(root: Path | None = None) -> dict[str, Any]:
    path = rules_path(root)
    data = copy.deepcopy(DEFAULTS)
    if path.exists():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = _merge(data, _upgrade(loaded))
    validate(data)
    return data


def validate(rules: dict[str, Any]) -> None:
    """Raise ValueError when a rule cannot be used."""

    limit = rules.get("auto_file_limit_inr")
    if limit is not None and int(limit) < 0:
        raise ValueError("auto_file_limit_inr cannot be negative")
    matching = rules["matching"]
    if matching["method"] not in MATCH_METHODS:
        raise ValueError(f"matching.method must be one of {', '.join(MATCH_METHODS)}")
    for name in ("llm_batch_size", "llm_line_cap"):
        if int(matching[name]) < 1:
            raise ValueError(f"matching.{name} must be at least 1")
    if not 0 <= float(matching["llm_threshold"]) <= 1:
        raise ValueError("matching.llm_threshold must be 0..1")
    if float(matching["llm_max_cost_usd"]) < 0:
        raise ValueError("matching.llm_max_cost_usd cannot be negative")
    ruleset(rules)  # checks ratios, check names and regexes
    quality = rules["data_quality"]
    bad = [item for item in quality["hold_severities"] if item not in SEVERITIES]
    if bad:
        raise ValueError(f"data_quality.hold_severities: unknown {bad}")
    if rules["standardize"]["date_order"] not in DATE_ORDERS:
        raise ValueError(
            f"standardize.date_order must be one of {', '.join(DATE_ORDERS)}"
        )
    if not 0 < float(rules["ingest"]["min_similarity"]) <= 1:
        raise ValueError("ingest.min_similarity must be 0..1")
    agent = rules["agent"]
    if int(agent["case_cap"]) < 0 or not 1 <= int(agent["step_cap"]) <= 50:
        raise ValueError("agent.case_cap >= 0 and agent.step_cap 1..50")
    chat = rules["chat"]
    if not 50 <= int(chat["max_question_chars"]) <= 4000:
        raise ValueError("chat.max_question_chars must be 50..4000")
    for name in ("session_question_limit", "rules_first_min_score", "faq_count"):
        if int(chat[name]) < 0:
            raise ValueError(f"chat.{name} cannot be negative")
    for name in ("daily_budget_usd", "monthly_budget_usd"):
        if float(chat[name]) < 0:
            raise ValueError(f"chat.{name} cannot be negative")


def ruleset(rules: dict[str, Any]) -> RuleSet:
    return RuleSet.from_mapping(rules["findings"])


def version(rules: dict[str, Any]) -> str:
    text = json.dumps(rules, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


def _coerce(current: Any, value: Any) -> Any:
    if isinstance(value, str):
        text = value.strip()
        if isinstance(current, bool):
            return text.lower() in {"1", "true", "yes", "on"}
        if isinstance(current, float):
            return float(text)
        if isinstance(current, int) or (current is None and text.isdigit()):
            return int(text)
        if isinstance(current, list):
            if text.startswith("["):
                return yaml.safe_load(text)
            return [part.strip() for part in text.split(",") if part.strip()]
        if text.lower() in {"null", "none", ""} and current is None:
            return None
        return text
    return value


def set_rule(key: str, value: Any, root: Path | None = None) -> dict[str, Any]:
    """Change one rule (dotted key, e.g. data_quality.gate) and write the file."""

    key = _ALIASES.get(key, key)
    parts = key.split(".")
    current = load_rules(root)
    node: Any = current
    for part in parts[:-1]:
        if not isinstance(node, dict) or part not in node:
            raise ValueError(f"{key} is not a rule in rules.yaml")
        node = node[part]
    leaf = parts[-1]
    if not isinstance(node, dict) or leaf not in node:
        raise ValueError(f"{key} is not a rule in rules.yaml")
    if isinstance(node[leaf], dict):
        raise ValueError(f"{key} is a section; set one of its keys")
    default: Any = DEFAULTS
    for part in parts:
        default = default.get(part) if isinstance(default, dict) else None
    empty = value is None or (
        isinstance(value, str) and value.strip().lower() in {"", "null", "none"}
    )
    if empty and default is None:
        # A rule that may be unset (the auto-file limit): empty means "not set",
        # never 0. An empty limit falls back to the data's own limit.
        node[leaf] = None
    elif empty:
        raise ValueError(f"{key} cannot be empty")
    else:
        node[leaf] = _coerce(node[leaf], value)
    validate(current)
    path = rules_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# ShelfGuard rules. Written by shelfguard.rules_config; see the defaults there.\n"
        + yaml.safe_dump(current, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return current


def get_rule(rules: dict[str, Any], key: str) -> Any:
    node: Any = rules
    for part in _ALIASES.get(key, key).split("."):
        node = node[part]
    return node


def step_overrides(rules: dict[str, Any], *, has_model: bool) -> dict[str, dict]:
    """Settings for usecase.yaml steps, from the rules file."""

    matching = rules["matching"]
    quality = rules["data_quality"]
    agent = rules["agent"]
    proof: dict[str, Any] = {
        "method": "agent" if agent["enabled"] else "rules",
        "agent_case_cap": int(agent["case_cap"]),
        "agent_step_cap": int(agent["step_cap"]),
        "rules": rules["findings"],
        "data_quality_gate": bool(quality["gate"]),
        "hold_severities": list(quality["hold_severities"]),
        "date_order": str(rules["standardize"]["date_order"]),
    }
    if rules.get("auto_file_limit_inr") is not None:
        proof["auto_file_limit_inr"] = int(rules["auto_file_limit_inr"])
    method = matching["method"]
    if method in ("llm", "cascade") and not has_model:
        method = "normalized"
    date_order = str(rules["standardize"]["date_order"])
    return {
        "agreements": {"date_order": date_order},
        "quality": {
            "date_order": date_order,
            "disabled_checks": list(quality["disabled_checks"]),
            "required_agreement_fields": list(quality["required_agreement_fields"]),
            "required_amendment_fields": list(quality["required_amendment_fields"]),
        },
        "matched": {
            "match_method": method,
            "guard_references": bool(matching["guard_references"]),
            "injection_patterns": list(rules["findings"]["injection_patterns"]),
            "llm_batch_size": int(matching["llm_batch_size"]),
            "llm_line_cap": int(matching["llm_line_cap"]),
            "llm_can_override": bool(matching["llm_can_override"]),
            "llm_threshold": float(matching["llm_threshold"]),
            "llm_approved": bool(matching["llm_approved"]) and has_model,
            "llm_max_cost_usd": float(matching["llm_max_cost_usd"]),
            "date_order": date_order,
        },
        "proof": proof,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Show or change usecase/rules.yaml")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("show")
    setter = sub.add_parser("set")
    setter.add_argument("key")
    setter.add_argument("value")
    args = parser.parse_args(argv)
    if args.command == "set":
        rules = set_rule(args.key, args.value)
        print(f"{args.key} = {get_rule(rules, args.key)!r} (rules {version(rules)})")
        return 0
    rules = load_rules()
    print(yaml.safe_dump(rules, sort_keys=False, allow_unicode=True))
    print(f"rules version {version(rules)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
