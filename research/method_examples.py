"""Why each matching method fails, with the lines it failed on.

For every method (literal, normalized, fuzzy_basic, fuzzy, and agentic's free
answer) and two data folders (clean data/out and clumsy data/clumsy), it lists the
lines the method gets wrong, grouped by what in the text defeated it, with a few
real examples each. The model's own failures come from the recorded runs in
research/misses/ (llm.jsonl, cascade.jsonl): nothing here calls a model. For the
lines agentic would send to the model, it says why and what that would cost.

What counts as right, without reading any answer key: the binding rule
(normalized) on the clean data, which scores 100% against the key
(research/scorecard.md). Clumsy data is the clean data with references garbled
and the same deal still named (data/clumsy.py), so the clean answer holds for it.

    python -m research.method_examples --clean data/out --clumsy data/clumsy
    -> research/method_examples.json and research/method_examples.md
"""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from research.benchmark import shown_path
from shelfguard.agreements import load_agreements
from shelfguard.csvdata import load_deductions, read_rows
from shelfguard.fuzzy import _NUMBER_REF, _PROMO_FRAGMENT, fuzzy_match, readings
from shelfguard.match_router import estimate, route_all
from shelfguard.matching import extract_codes, match_one, squeeze, structural_candidates
from shelfguard.models import AgreementView, Deduction
from shelfguard.notes import strip_injection

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
METHODS = ("literal", "normalized", "fuzzy_basic", "fuzzy", "agentic")
EXAMPLES_PER_CAUSE = 4

# What a method cannot do, by method: the rule it follows, in a sentence.
LIMITS = {
    "literal": "reads a code only when it is printed exactly as a code (A012, PC-1012).",
    "normalized": "reads a code in any spacing (A 012, PC1012) but needs its own letters and digits; the binding rule.",
    "fuzzy_basic": "scores each deal by word overlap with the text and keeps only the top one.",
    "fuzzy": "reads lookalike letters (O for 0, l for 1), zero padding, agreement numbers and serials, and checks the deal against the stores and month.",
    "agentic": "takes the free answer (rules, or fuzzy when it is sure) and sends the unsure lines to the model, only with approval.",
    "agentic_approved": "agentic after approval: the unsure lines (confidence under 0.3) answered by the model, the rest free. From the recorded run in research/agentic_approved_clumsy.json.",
    "model": "reads the text like a person, against the retailer's agreements; it costs money and can be wrong.",
}


def _written_as(span: str, forms: list[str]) -> str:
    """How a span spells one of the deal's codes differently: a cause, in words."""

    tokens = re.findall(r"[A-Za-z0-9]+", span)
    if len(tokens) >= 3 and sum(1 for token in tokens if len(token) == 1) >= 3:
        return "a code with every character spaced ('A 0 7 1')"
    squeezed = squeeze(span)
    if squeezed in forms:
        return "a code written with another separator ('A-030', 'NVR004250855')"
    if any(ch.isalpha() for ch in squeezed[1:]) and any(
        ch.isdigit() for ch in squeezed
    ):
        return "a scanned letter in place of a digit (O for 0, l for 1)"
    return "a code with its zero padding changed ('A14' for A014)"


def cause(
    text: str,
    deduction: Deduction,
    agreements: Sequence[AgreementView],
    got: list[str],
    want: list[str],
) -> tuple[str, str]:
    """What in the text defeated the method: a group name and the line's own detail.

    The same words for every method, so a line that beats several methods is
    filed under one cause in each. Fuzzy's readings say how the deal the method
    missed is written ('agmt # 48', 'A0I4'), or the text names none.
    """

    clean, steered = strip_injection(text)
    if steered:
        return (
            "a steering sentence in the note",
            "a sentence tells the reader what to match",
        )
    own = [item for item in agreements if item.retailer_id == deduction.retailer_id]
    by_id = {item.agreement_id: item for item in own}
    missing = [item for item in want if item not in got]
    found = {item.agreement_id: item for item in readings(clean, own)}
    for agreement_id in missing:
        reading = found.get(agreement_id)
        if reading is None:
            continue
        span = reading.span.strip()
        if reading.how == "serial":
            return (
                "only the serial of the promo code ('...4463')",
                f"'{span}' is {agreement_id}",
            )
        if reading.how == "number":
            if re.search(r"\d", span):
                return (
                    "the agreement named by its number ('agrmt no. 14'), not its code",
                    f"'{span}' is {agreement_id}",
                )
            return (
                "the agreement named by a spelled number ('deal fourteen')",
                f"'{span}' is {agreement_id}",
            )
        agreement = by_id.get(agreement_id)
        forms = (
            [squeeze(agreement.agreement_id), squeeze(agreement.promo_code)]
            if agreement
            else []
        )
        return _written_as(span, forms), f"'{span}' is {agreement_id}"
    if missing and _PROMO_FRAGMENT.search(clean):
        return (
            "the promo code broken into scrambled pieces",
            "no free reading puts the pieces back together",
        )
    if missing and _NUMBER_REF.search(clean):
        return (
            "a number that is not a deal of this retailer",
            "the number names no agreement",
        )
    ids, promos = extract_codes(clean, flex=True)
    extra = [item for item in got if item not in want]
    if not missing and extra:
        return (
            "a deal read that the text does not name",
            f"{', '.join(extra)} is not named",
        )
    if ids or promos:
        return (
            "a code this retailer does not have",
            "under binding rule 2 that is no agreement",
        )
    fits = structural_candidates(deduction, list(agreements))
    if len(fits) > 1:
        return (
            "no code; several deals fit the stores and month",
            "the tie-break takes the fewest stores, then the lowest id",
        )
    return (
        "no code; the stores and month decide",
        "the deal is the one covering the cited stores that month",
    )


def explain(
    method: str,
    reason: str,
    detail: str,
    got: list[str],
    want: list[str],
    fuzzy_evidence: str,
) -> str:
    """Why this method, on this line, gave this answer: plain words."""

    got_text = ", ".join(got) or "no agreement"
    want_text = ", ".join(want) or "no agreement"
    if method == "fuzzy_basic" and len(want) > 1 and len(got) == 1:
        return f"Two deals are named; word overlap keeps only {got_text}, right is {want_text}."
    if method == "fuzzy_basic" and reason.startswith("no code"):
        return (
            f"No code, so the stores and month decide, but word overlap picks the deal whose "
            f"text shares the most words: {got_text}; right is {want_text}."
        )
    if method == "fuzzy" and fuzzy_evidence:
        return f"Fuzzy read: {fuzzy_evidence}. It answered {got_text}; right is {want_text}."
    return f"{detail[0].upper()}{detail[1:]}. This method {LIMITS[method]} It answered {got_text}; right is {want_text}."


def _answers(
    deductions: Sequence[Deduction], agreements: Sequence[AgreementView]
) -> dict[str, dict[str, list[str]]]:
    listed = list(agreements)
    out: dict[str, dict[str, list[str]]] = {
        method: {
            item.deduction_id: match_one(item, listed, method=method)
            for item in deductions
        }
        for method in METHODS
        if method != "agentic"
    }
    out["agentic"] = {
        route.deduction_id: route.answer for route in route_all(deductions, listed)
    }
    return out


def _load(data_dir: Path) -> tuple[list[Deduction], list[AgreementView]]:
    views = load_agreements(data_dir / "agreements", read_rows(data_dir / "stores.csv"))
    return load_deductions(data_dir / "deductions.csv"), views


def examine(
    name: str,
    data_dir: Path,
    truth: dict[str, list[str]],
) -> dict[str, Any]:
    deductions, agreements = _load(data_dir)
    answers = _answers(deductions, agreements)
    approved = HERE / f"agentic_approved_{name}.json"
    methods_here: tuple[str, ...] = METHODS
    record: dict[str, Any] = {}
    if approved.exists():
        record = json.loads(approved.read_text(encoding="utf-8"))
        answers["agentic_approved"] = {
            item.deduction_id: record["matches"].get(
                item.deduction_id, answers["agentic"][item.deduction_id]
            )
            for item in deductions
        }
        methods_here = (*METHODS, "agentic_approved")
    by_id = {item.deduction_id: item for item in deductions}
    routes = {route.deduction_id: route for route in route_all(deductions, agreements)}
    methods: dict[str, Any] = {}
    for method in methods_here:
        wrong: dict[str, list[dict[str, Any]]] = {}
        right = 0
        for deduction_id, got in answers[method].items():
            want = truth.get(deduction_id)
            if want is None:
                continue
            if set(got) == set(want):
                right += 1
                continue
            item = by_id[deduction_id]
            text = item.reference_text or ""
            reason, detail = cause(text, item, agreements, got, want)
            evidence = (
                fuzzy_match(item, strip_injection(text)[0], agreements).evidence
                if method == "fuzzy"
                else ""
            )
            row: dict[str, Any] = {
                "deduction_id": deduction_id,
                "retailer_id": item.retailer_id,
                "reference_text": text,
                "got": got,
                "right": want,
                "why": explain(method, reason, detail, got, want, evidence),
            }
            if method == "agentic":
                route = routes[deduction_id]
                row["confidence"] = route.confidence
                row["sent_to_model"] = route.needs_model
            wrong.setdefault(reason, []).append(row)
        causes = [
            {
                "cause": reason,
                "lines": len(rows),
                "examples": rows[:EXAMPLES_PER_CAUSE],
            }
            for reason, rows in sorted(wrong.items(), key=lambda kv: -len(kv[1]))
        ]
        scored = right + sum(len(rows) for rows in wrong.values())
        entry: dict[str, Any] = {
            "rule": LIMITS[method],
            "right": right,
            "wrong": scored - right,
            "lines": scored,
            "causes": causes,
        }
        if method == "agentic":
            caught = sum(
                1 for rows in wrong.values() for row in rows if row.get("sent_to_model")
            )
            entry["wrong_but_sent_to_model"] = caught
            entry["wrong_and_kept"] = scored - right - caught
        methods[method] = entry
    unsure = [route for route in routes.values() if route.needs_model]
    plan = estimate(list(routes.values()), deductions, agreements)
    reasons: dict[str, int] = {}
    for route in unsure:
        reasons[route.reason] = reasons.get(route.reason, 0) + 1
    if record:
        methods["agentic_approved"]["model_run"] = {
            k: record.get(k)
            for k in ("threshold_lines", "calls", "cost_usd", "seconds", "input_tokens", "output_tokens")
        }
    return {
        "data": name,
        "folder": shown_path(data_dir),
        "methods": methods,
        "model_would_be_asked": {
            "lines": len(unsure),
            "calls": plan.calls,
            "input_tokens": plan.input_tokens,
            "output_tokens": plan.output_tokens,
            "why": reasons,
            "examples": [
                {
                    "deduction_id": route.deduction_id,
                    "reference_text": route.reference_text,
                    "free_answer": route.answer,
                    "confidence": route.confidence,
                    "why": route.reason,
                }
                for route in sorted(unsure, key=lambda r: r.deduction_id)[:8]
            ],
        },
    }


def recorded_model_misses(folder: Path) -> list[dict[str, Any]]:
    """The model's own failures, from earlier recorded runs (no model is called here)."""

    rows: list[dict[str, Any]] = []
    for name in ("llm.jsonl", "cascade.jsonl"):
        path = folder / name
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            if not item.get("reference_text"):
                continue
            rows.append(
                {
                    "run": name.removesuffix(".jsonl"),
                    "deduction_id": item.get("deduction_id"),
                    "reference_text": item.get("reference_text"),
                    "got": item.get("got_agreements"),
                    "right": item.get("expected_agreements"),
                    "failure_mode": item.get("failure_mode"),
                    "why": item.get("judge_explanation") or item.get("note") or "",
                }
            )
    return rows


def build(clean: Path, clumsy: Path | None) -> dict[str, Any]:
    deductions, agreements = _load(clean)
    truth = {
        item.deduction_id: match_one(item, agreements, method="normalized")
        for item in deductions
    }
    report: dict[str, Any] = {
        "truth": (
            "The binding rule (normalized) on the clean data, which scores 100% "
            "against the answer key (research/scorecard.md). No key is read here."
        ),
        "rules": LIMITS,
        "datasets": [examine("clean", clean, truth)],
        "model_misses": recorded_model_misses(HERE / "misses"),
    }
    if clumsy is not None and (clumsy / "deductions.csv").exists():
        report["datasets"].append(examine("clumsy", clumsy, truth))
    return report


def markdown(report: dict[str, Any]) -> str:
    out = [
        "# Why each matching method fails",
        "",
        "Written by `python -m research.method_examples`. " + report["truth"],
        "",
    ]
    for data in report["datasets"]:
        out += [f"## {data['data'].capitalize()} data ({data['folder']})", ""]
        out += [
            "| Method | Right | Wrong | What it does |",
            "| --- | ---: | ---: | --- |",
        ]
        for method, entry in data["methods"].items():
            out.append(
                f"| {method} | {entry['right']} | {entry['wrong']} | {entry['rule']} |"
            )
        agentic = data["methods"]["agentic"]
        if agentic["wrong"]:
            out += [
                "",
                f"Agentic's {agentic['wrong']} wrong free answers: "
                f"{agentic['wrong_but_sent_to_model']} are among the lines it sends to the model "
                f"(with approval), {agentic['wrong_and_kept']} are kept without asking.",
            ]
        out.append("")
        for method, entry in data["methods"].items():
            if not entry["causes"]:
                continue
            out += [f"### Where {method} fails", ""]
            for group in entry["causes"]:
                out.append(f"- **{group['cause']}** ({group['lines']} lines)")
                for row in group["examples"][:2]:
                    out.append(
                        f"  - {row['deduction_id']} `{row['reference_text']}`: {row['why']}"
                    )
            out.append("")
        ask = data["model_would_be_asked"]
        out += [
            f"### What agentic would ask the model: {ask['lines']} lines, "
            f"{ask['calls']} calls, ~{ask['input_tokens']} tokens in",
            "",
        ]
        for why, count in ask["why"].items():
            out.append(f"- {count}: {why}")
        out.append("")
    if report["model_misses"]:
        out += ["## Where the model failed (recorded runs)", ""]
        for row in report["model_misses"]:
            out.append(
                f"- {row['run']} {row['deduction_id']} `{row['reference_text']}`: answered "
                f"{', '.join(row['got'] or []) or 'no agreement'}, right is "
                f"{', '.join(row['right'] or []) or 'no agreement'}. {row['why']}"
            )
        out.append("")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Why each matching method fails")
    parser.add_argument("--clean", type=Path, default=ROOT / "data" / "out")
    parser.add_argument("--clumsy", type=Path, default=ROOT / "data" / "clumsy")
    parser.add_argument("--out", type=Path, default=HERE)
    args = parser.parse_args(argv)
    report = build(args.clean, args.clumsy)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "method_examples.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (args.out / "method_examples.md").write_text(markdown(report), encoding="utf-8")
    for data in report["datasets"]:
        line = ", ".join(
            f"{method} {entry['right']}/{entry['lines']}"
            for method, entry in data["methods"].items()
        )
        print(f"{data['data']}: {line}")
    print(f"wrote {args.out / 'method_examples.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
