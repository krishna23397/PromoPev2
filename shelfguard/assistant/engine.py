"""answer(): one question in, one grounded answer out, with its trace.

guard the question -> check the cache -> load the data (once per version)
-> plan (model loop, or rule planner) -> run tools (guarded, cached)
-> compose -> grounding check -> redact -> remember -> metrics + trace
"""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from pathlib import Path
from typing import Any

from contract.model import Model
from shelfguard.assistant import guard
from shelfguard.assistant.data import load, scoped
from shelfguard.assistant.memory import Memory
from shelfguard.assistant.planner import (
    PROMPT_VERSION,
    model_loop,
    rule_plan,
    slots,
)
from shelfguard.assistant.rag import build
from shelfguard.assistant.tools import BY_NAME, REGISTRY_VERSION, Ctx
from shelfguard.rules_config import load_rules, root_dir, ruleset, version
from shelfguard.scope import EVERYTHING, Scope

_TOOL_CACHE: dict[str, dict[str, Any]] = {}


class _Trace:
    def __init__(self) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.spans: list[dict[str, Any]] = []

    def span(self, name: str, started: float, detail: str = "") -> None:
        self.spans.append(
            {
                "name": name,
                "ms": round((time.perf_counter() - started) * 1000, 2),
                "detail": detail[:300],
            }
        )


_FAILED = {"Query refused", "Not allowed"}


def _memory(root: Path) -> Memory:
    return Memory(root / "research" / "promo_memory.sqlite")


def dashboard(root: Path | None = None) -> dict[str, Any]:
    return _memory(root or root_dir()).dashboard()


def answer(
    question: str,
    mode: str,
    data_dir: Path,
    results_path: Path,
    root: Path | None = None,
    *,
    session: str = "default",
    model: Model | None = None,
    scope: Scope = EVERYTHING,
) -> dict[str, Any]:
    started = time.perf_counter()
    root = root or root_dir()
    mode = mode if mode in ("ask", "inspect") else "ask"
    text = " ".join((question or "").split())
    trace = _Trace()
    log = guard.GuardLog()
    rules = load_rules(root)
    chat = rules["chat"]
    memory = _memory(root)
    versions = {
        "prompt": PROMPT_VERSION,
        "tools": REGISTRY_VERSION,
        "rules": version(rules),
        "data": "",
        "model": model.label if model else "none",
    }

    def finish(result: dict[str, Any]) -> dict[str, Any]:
        result["text"] = guard.redact(result.get("text", ""), log)
        result["guard"] = log.events
        result["trace"] = trace.spans
        result["trace_id"] = trace.id
        result["versions"] = versions
        result["metrics"]["latency_ms"] = round(
            (time.perf_counter() - started) * 1000, 1
        )
        # Flat copies for older callers of the desk API.
        result["latency_ms"] = result["metrics"]["latency_ms"]
        result["model_calls"] = result["metrics"]["model_calls"]
        result["cached"] = result["metrics"]["cache_hit"]
        result["tool"] = (
            result["tools"][0]["tool"]
            if result.get("tools")
            else ("refused" if result.get("refused") else "none")
        )
        memory.record(session, mode, result)
        return result

    step = time.perf_counter()
    refusal = guard.check_question(text, mode, int(chat["max_question_chars"]))
    trace.span("guard_input", step, refusal or "ok")
    if refusal:
        log.add("question refused")
        return finish(
            {
                "mode": mode,
                "title": "Not answered",
                "text": refusal,
                "rows": [],
                "chart": None,
                "citations": [],
                "tools": [],
                "refused": True,
                "metrics": _metrics("guard", 0, {}, cache_hit=False),
            }
        )

    step = time.perf_counter()
    rule_set = ruleset(rules)
    data = load(
        data_dir, results_path, rule_set, str(rules["standardize"]["date_order"])
    )
    # The master filter: every tool, and the model, sees the slice only.
    data = scoped(data, scope)
    versions["data"] = data.version
    versions["scope"] = data.scope_text or "all"
    trace.span(
        "load_data",
        step,
        f"version {data.version}"
        + (f"; filter {data.scope_text}" if data.scope_text else ""),
    )

    remembered = memory.entities(session)
    found = slots(text, data.retailers, remembered, data.id_widths())
    is_write = mode == "inspect" and text.lower().startswith("set ")
    key = hashlib.sha256(
        "|".join(
            [
                mode,
                " ".join(re.sub(r"[^\w\s.-]", " ", text.lower()).split()),
                repr(sorted(found.items())),
                *versions.values(),
            ]
        ).encode("utf-8")
    ).hexdigest()
    if chat["cache_answers"] and not is_write:
        step = time.perf_counter()
        cached = memory.cache_get(key)
        trace.span("cache", step, "hit" if cached else "miss")
        if cached is not None:
            cached["metrics"] = {
                **cached["metrics"],
                "cache_hit": True,
                "model_calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
            }
            memory.remember(
                session,
                mode,
                text,
                cached["text"],
                [t["tool"] for t in cached["tools"]],
                int(chat["history_turns"]),
            )
            return finish(cached)

    index_holder: dict[str, Any] = {}

    def search(query: str, k: int) -> list[dict[str, Any]]:
        if "index" not in index_holder:
            begin = time.perf_counter()
            index_holder["index"] = build(
                root, data_dir, data.agreement_text, data.version
            )
            trace.span(
                "rag_index", begin, f"{len(index_holder['index'].chunks)} chunks"
            )
        begin = time.perf_counter()
        hits = index_holder["index"].search(
            query, k=min(k, int(chat["rag_top_k"]) * 2), model=model
        )
        trace.span("rag_search", begin, f"{len(hits)} hits")
        return [hit.as_dict() for hit in hits]

    ctx = Ctx(
        data=data,
        root=root,
        results_path=results_path,
        search=search,
        dashboard=memory.dashboard,
    )
    calls_made: list[dict[str, Any]] = []

    def run_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
        tool = BY_NAME.get(name)
        if tool is None or not tool.allowed(mode):
            log.add(f"blocked tool {name} in {mode}")
            return {
                "title": "Not allowed",
                "text": f"{name} is not available in this mode.",
                "rows": [],
                "chart": None,
                "citations": [],
            }
        clean = guard.clean_args(dict(args or {}), log)
        if tool.writes:
            clean = {
                key: args.get(key)
                for key in ("key", "value")
                if args.get(key) is not None
            }
        tool_key = f"{name}|{sorted(clean.items())}|{data.version}|{versions['rules']}"
        begin = time.perf_counter()
        hit = tool_key in _TOOL_CACHE and not tool.writes
        result = _TOOL_CACHE[tool_key] if hit else tool.fn(ctx, clean)
        if not tool.writes:
            _TOOL_CACHE[tool_key] = result
            if len(_TOOL_CACHE) > 256:
                _TOOL_CACHE.pop(next(iter(_TOOL_CACHE)))
        trace.span(
            f"tool:{name}",
            begin,
            f"{len(result.get('rows') or [])} rows{' (cached)' if hit else ''}",
        )
        calls_made.append(
            {
                "tool": name,
                "args": clean,
                "ms": trace.spans[-1]["ms"],
                "rows": len(result.get("rows") or []),
                "cached": hit,
            }
        )
        return result

    results: list[dict[str, Any]] = []
    usage: dict[str, Any] = {}
    planner = "rules"
    text_out = ""
    grounded_ok = True
    if model is not None:
        summary, recent = memory.history(session, int(chat["history_turns"]))
        context_lines = []
        if summary:
            context_lines.append(f"Earlier in this conversation: {summary}")
        for turn in recent:
            context_lines.append(f"Q: {turn['question']}\nA: {turn['answer'][:300]}")
        if remembered:
            context_lines.append(
                "Last mentioned: "
                + ", ".join(f"{k}={v}" for k, v in remembered.items())
            )
        if found:
            context_lines.append(
                "Read from the question: "
                + ", ".join(f"{k}={v}" for k, v in found.items())
            )
        step = time.perf_counter()
        turn = model_loop(
            model,
            mode,
            text,
            "\n".join(context_lines),
            run_tool,
            max_tool_calls=int(chat["max_tool_calls"]),
            rows_to_model=int(chat["rows_to_model"]),
            data=data,
        )
        trace.span("model_loop", step, turn.error or f"{len(turn.calls)} tool calls")
        usage = turn.usage
        results = turn.results
        if turn.error or not turn.answer:
            log.add(f"model fell back to the rule planner: {turn.error or 'no answer'}")
        else:
            planner = "model"
            # Each value on its own, so CSV commas never glue two numbers into one.
            observations = "\n".join(
                f"{item.get('text', '')} "
                + " ".join(
                    str(value)
                    for row in item.get("rows") or []
                    for value in row.values()
                )
                for item in results
            )
            missing = guard.grounded(turn.answer, observations + " " + text)
            if missing:
                grounded_ok = False
                log.add(f"ungrounded numbers {missing[:5]}: replaced by the tool text")
            else:
                text_out = turn.answer
    if planner == "rules":
        step = time.perf_counter()
        plan = rule_plan(text, mode, found, remembered.get(f"last_tool_{mode}", ""))
        trace.span("rule_plan", step, ", ".join(name for name, _ in plan.calls))
        if not results:
            results = [run_tool(name, args) for name, args in plan.calls]
    if not text_out:
        worked = [item for item in results if item.get("title") not in _FAILED]
        text_out = " ".join(
            item["text"] for item in worked or results if item.get("text")
        )

    ordered = list(reversed(results)) if planner == "model" else results
    primary = (
        next((item for item in ordered if item.get("chart")), None)
        or next((item for item in ordered if item.get("rows")), None)
        or (results[0] if results else None)
    )
    citations: list[dict[str, str]] = []
    for item in results:
        for citation in item.get("citations") or []:
            if citation not in citations:
                citations.append(citation)
    result = {
        "mode": mode,
        "title": primary["title"] if primary else "",
        "text": text_out or "No tool could answer that.",
        "rows": (primary or {}).get("rows") or [],
        "chart": (primary or {}).get("chart"),
        "citations": citations[:10],
        "tools": calls_made,
        "refused": False,
        "metrics": _metrics(
            planner, len(calls_made), usage, cache_hit=False, grounded=grounded_ok
        ),
    }
    entities = {kind: value for kind, value in found.items() if kind.endswith("_id")}
    if calls_made:
        entities[f"last_tool_{mode}"] = calls_made[0]["tool"]
    memory.set_entities(session, entities)
    memory.remember(
        session,
        mode,
        text,
        result["text"],
        [call["tool"] for call in calls_made],
        int(chat["history_turns"]),
    )
    if chat["cache_answers"] and not is_write and grounded_ok:
        memory.cache_put(key, {key_: value for key_, value in result.items()})
    return finish(result)


def _metrics(
    planner: str,
    tool_calls: int,
    usage: dict[str, Any],
    *,
    cache_hit: bool,
    grounded: bool = True,
) -> dict[str, Any]:
    return {
        "planner": planner,
        "tool_calls": tool_calls,
        "model_calls": int(usage.get("calls", 0)),
        "input_tokens": int(usage.get("input_tokens", 0)),
        "output_tokens": int(usage.get("output_tokens", 0)),
        "cost_usd": round(float(usage.get("cost_usd", 0.0)), 6),
        "cache_hit": cache_hit,
        "grounded": grounded,
        "latency_ms": 0.0,
    }
