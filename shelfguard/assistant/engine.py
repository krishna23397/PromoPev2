"""answer(): one question in, one grounded answer out, with its trace.

guard the question -> the chat's question limit -> load the data (once per version)
-> check the cache -> choose who answers: a ready-made FAQ, the rule planner when it
is sure (rules first), or the model (unless today's or this month's AI budget is
spent) -> run tools (guarded, cached) -> compose -> grounding check -> say so when
unsure -> redact -> remember -> metrics + trace + what the chat has used so far
"""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from pathlib import Path
from typing import Any

from contract.model import Model
from shelfguard.assistant import faq as faqs
from shelfguard.assistant import guard
from shelfguard.assistant.data import Data, load, scoped
from shelfguard.assistant.memory import Memory
from shelfguard.assistant.planner import (
    PROMPT_VERSION,
    SURE,
    Plan,
    model_loop,
    rule_plan,
    slots,
)
from shelfguard.assistant.rag import build
from shelfguard.assistant.tools import BY_NAME, REGISTRY_VERSION, Ctx
from shelfguard.rules_config import load_rules, root_dir, ruleset, version
from shelfguard.scope import EVERYTHING, Scope

_TOOL_CACHE: dict[str, dict[str, Any]] = {}
_FAQ_CACHE: dict[tuple[str, ...], dict[str, Any]] = {}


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
_COVERS = re.compile(r"covers (\d+)%")

# Where to look instead, when the assistant is not sure
_LOOK_INSTEAD = [
    {"label": "Analyst queue", "path": "/shelfguard/analyst"},
    {"label": "All deductions", "path": "/shelfguard/deductions"},
    {"label": "Agreements", "path": "/shelfguard/agreements"},
]


def _memory(root: Path) -> Memory:
    return Memory(root / "research" / "promo_memory.sqlite")


# ---------- the AI budget ----------


def _period_starts() -> tuple[float, float]:
    """The start of today and of this month, on the server's local calendar."""
    now = time.localtime()
    day = time.mktime((now.tm_year, now.tm_mon, now.tm_mday, 0, 0, 0, 0, 0, -1))
    month = time.mktime((now.tm_year, now.tm_mon, 1, 0, 0, 0, 0, 0, -1))
    return day, month


def _budget(memory: Memory, chat: dict[str, Any]) -> dict[str, Any]:
    day_start, month_start = _period_starts()
    out: dict[str, Any] = {}
    for period, since in (("day", day_start), ("month", month_start)):
        cap = float(
            chat.get(f"{'daily' if period == 'day' else 'monthly'}_budget_usd") or 0
        )
        spent = memory.spent_since(since)
        out[period] = {
            "cap_usd": cap,
            "spent_usd": round(spent, 6),
            "left_usd": round(max(cap - spent, 0.0), 6) if cap > 0 else None,
            "reached": cap > 0 and spent >= cap,
        }
    out["reached"] = out["day"]["reached"] or out["month"]["reached"]
    return out


def budget(root: Path | None = None) -> dict[str, Any]:
    """Today's and this month's model spend on answers, against the caps in the rules."""
    root = root or root_dir()
    return _budget(_memory(root), load_rules(root)["chat"])


def dashboard(root: Path | None = None) -> dict[str, Any]:
    root = root or root_dir()
    return {**_memory(root).dashboard(), "budget": budget(root)}


def session_usage(session: str, root: Path | None = None) -> dict[str, Any]:
    """What one chat has used, and how many questions it has left."""
    root = root or root_dir()
    limit = int(load_rules(root)["chat"].get("session_question_limit") or 0)
    return _with_limit(_memory(root).session_usage(session), limit)


def _with_limit(usage: dict[str, Any], limit: int) -> dict[str, Any]:
    left = max(limit - usage["asked"], 0) if limit else None
    return {**usage, "limit": limit, "left": left}


# ---------- ready-made answers ----------


def _load(
    data_dir: Path, results_path: Path, rules: dict[str, Any], scope: Scope
) -> Data:
    data = load(
        data_dir,
        results_path,
        ruleset(rules),
        str(rules["standardize"]["date_order"]),
    )
    # The master filter: every tool, and the model, sees the slice only.
    return scoped(data, scope)


def faq_answers(
    data_dir: Path,
    results_path: Path,
    root: Path | None = None,
    scope: Scope = EVERYTHING,
) -> dict[str, Any]:
    """The Playground's FAQs, answered from the data by their tools: no model, $0.

    Kept per data version, rules version and filter, so they are worked out once a run
    and change when the data does; the AI-cost one is read afresh each time.
    """
    root = root or root_dir()
    rules = load_rules(root)
    count = int(rules["chat"].get("faq_count") or 0)
    data = _load(data_dir, results_path, rules, scope)
    memory = _memory(root)

    def search(query: str, k: int) -> list[dict[str, Any]]:
        index = build(root, data_dir, data.agreement_text, data.version)
        return [hit.as_dict() for hit in index.search(query, k=k)]

    ctx = Ctx(
        data=data,
        root=root,
        results_path=results_path,
        search=search,
        dashboard=memory.dashboard,
    )
    if len(_FAQ_CACHE) > 300:
        _FAQ_CACHE.clear()
    out: list[dict[str, Any]] = []
    for item in faqs.shown(count):
        key = (item.id, data.version, version(rules), scope.key())
        reply = None if item.live else _FAQ_CACHE.get(key)
        if reply is None:
            try:
                reply = BY_NAME[item.tool].fn(ctx, dict(item.args))
            except Exception as exc:  # one broken answer must not hide the others
                reply = {"title": item.question, "text": f"Not available: {exc}"}
            if not item.live:
                _FAQ_CACHE[key] = reply
        out.append(
            {
                "id": item.id,
                "topic": item.topic,
                "question": item.question,
                "title": reply.get("title", ""),
                "text": reply.get("text", ""),
                "rows": len(reply.get("rows") or []),
            }
        )
    return {
        "faqs": out,
        "count": count,
        "scope": data.scope_text or "all",
        "data_version": data.version,
    }


# ---------- one answer ----------


def _usable(results: list[dict[str, Any]]) -> bool:
    """At least one tool gave rows, or a text that is an answer and not a refusal."""
    return any(
        item.get("rows")
        or (
            item.get("text")
            and item.get("title") not in _FAILED
            and not str(item.get("text", "")).startswith("Nothing ")
        )
        for item in results
    )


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
    limit = int(chat.get("session_question_limit") or 0)
    versions = {
        "prompt": PROMPT_VERSION,
        "tools": REGISTRY_VERSION,
        "rules": version(rules),
        "data": "",
        "model": model.label if model else "none",
    }

    # What the answer was given to work with: the context window, shown on every answer.
    context: dict[str, Any] = {
        "window_turns": int(chat["history_turns"]),
        "turns": 0,
        "summary": "",
        "remembered": {},
        "from_question": {},
        "tokens": 0,
        "max_tool_calls": int(chat["max_tool_calls"]),
        "rows_to_model": int(chat["rows_to_model"]),
    }

    def finish(result: dict[str, Any]) -> dict[str, Any]:
        result["text"] = guard.redact(result.get("text", ""), log)
        result["context"] = context
        result["steps"] = reasoning_steps(result, context, log.events)
        result["guard"] = log.events
        result["trace"] = trace.spans
        result["trace_id"] = trace.id
        result["versions"] = versions
        result.setdefault("route", result["metrics"]["planner"])
        result.setdefault("unsure", None)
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
        # What this chat has used so far, this answer included: the question counter
        # and the cost receipt read it.
        result["session"] = _with_limit(memory.session_usage(session), limit)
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

    # A ready-made FAQ is free and does not count against the chat's limit.
    faq_hit = faqs.match(text) if mode == "ask" else None
    if limit and faq_hit is None and memory.session_usage(session)["asked"] >= limit:
        log.add(f"question limit reached: {limit} in this chat")
        trace.span("limit", time.perf_counter(), f"{limit} questions asked")
        return finish(
            {
                "mode": mode,
                "title": "This chat has used its questions",
                "text": (
                    f"This chat has asked its {limit} questions, the most one chat may "
                    "ask. Start a new chat to keep going. The receipt below shows what "
                    "this chat used. The ready-made questions on the start screen stay "
                    "free."
                ),
                "rows": [],
                "chart": None,
                "citations": [],
                "tools": [],
                "refused": False,
                "limit_reached": True,
                "route": "limit",
                "metrics": _metrics("limit", 0, {}, cache_hit=False),
            }
        )

    step = time.perf_counter()
    data = _load(data_dir, results_path, rules, scope)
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
    earlier, recent_turns = memory.history(session, int(chat["history_turns"]))
    context_text = context_block(earlier, recent_turns, remembered, found)
    context.update(
        {
            "turns": len(recent_turns),
            "summary": earlier,
            "remembered": {
                k: v for k, v in remembered.items() if not k.startswith("last_tool")
            },
            "from_question": dict(found),
            "tokens": len(context_text) // 4 if context_text else 0,
        }
    )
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
            # A FAQ stays a FAQ (free, not counted); anything else was answered before
            if cached["metrics"].get("planner") != "faq":
                cached["route"] = "cache"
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
        found_hits = [hit.as_dict() for hit in hits]
        index_holder["last_hits"] = found_hits
        return found_hits

    ctx = Ctx(
        data=data,
        root=root,
        results_path=results_path,
        search=search,
        dashboard=memory.dashboard,
    )
    calls_made: list[dict[str, Any]] = []

    def run_tool(
        name: str, args: dict[str, Any], *, trusted: bool = False
    ) -> dict[str, Any]:
        tool = BY_NAME.get(name)
        # A FAQ names its tool itself, so a reader tool of either mode may answer it
        allowed = tool is not None and (
            tool.allowed(mode) or (trusted and not tool.writes)
        )
        if tool is None or not allowed:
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
    route = "rules"
    text_out = ""
    grounded_ok = True

    # Who answers. The AI budget first: past it, the rules answer at $0.
    over_budget = False
    if model is not None:
        spend = _budget(memory, chat)
        if spend["reached"]:
            period = "today's" if spend["day"]["reached"] else "this month's"
            cap = spend["day" if spend["day"]["reached"] else "month"]
            log.add(
                f"{period} AI budget is spent (${cap['spent_usd']:.4f} of "
                f"${cap['cap_usd']:.2f}): answered by the rules, no model"
            )
            trace.span("budget", time.perf_counter(), f"{period} budget reached")
            model, over_budget, route = None, True, "budget"
    # Rules first: when the rule planner is sure (a FAQ, an id, a follow-up, or words
    # that name one tool clearly), the model is not asked at all.
    names = {
        word
        for name in data.retailers.values()
        for word in re.findall(r"[a-z]{2,}", str(name).lower())
    }
    rule = rule_plan(text, mode, found, remembered.get(f"last_tool_{mode}", ""), names)
    # Sure: a FAQ, or keywords that name one tool clearly and no word the tool does not
    # answer. A named id alone is not enough: "products for S116" is not its profile.
    sure = faq_hit is not None or (
        rule.covered and rule.score >= int(chat.get("rules_first_min_score") or 0)
    )
    held: Model | None = None
    if model is not None and chat.get("rules_first", True) and sure:
        held, model, route = model, None, "rules_first"
        trace.span(
            "route",
            time.perf_counter(),
            f"rules first: the rule planner is sure (score {rule.score}), no model",
        )

    def think(with_model: Model) -> None:
        nonlocal results, usage, planner, route, text_out, grounded_ok
        step = time.perf_counter()
        turn = model_loop(
            with_model,
            mode,
            text,
            context_text,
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
            return
        planner = route = "model"
        # Each value on its own, so CSV commas never glue two numbers into one.
        observations = "\n".join(
            f"{item.get('text', '')} "
            + " ".join(
                str(value) for row in item.get("rows") or [] for value in row.values()
            )
            for item in results
        )
        missing = guard.grounded(turn.answer, observations + " " + text)
        if missing:
            grounded_ok = False
            log.add(f"ungrounded numbers {missing[:5]}: replaced by the tool text")
        else:
            text_out = turn.answer

    if model is not None:
        think(model)
    fell_to_search = False
    if planner == "rules":
        step = time.perf_counter()
        plan: Plan = (
            Plan([(faq_hit.tool, dict(faq_hit.args))], "faq", SURE) if faq_hit else rule
        )
        if faq_hit is not None:
            planner = route = "faq"
        fell_to_search = (
            plan.score == 0 and bool(plan.calls) and plan.calls[0][0] == "search"
        )
        trace.span("rule_plan", step, ", ".join(name for name, _ in plan.calls))
        if not results:
            results = [
                run_tool(name, args, trusted=faq_hit is not None)
                for name, args in plan.calls
            ]
    # The rules were sure but found nothing: the model gets its turn after all.
    if route == "rules_first" and held is not None and not _usable(results):
        log.add("the rules found nothing: asked the model after all")
        saved, results = results, []
        think(held)
        if planner != "model" and not results:
            results = saved
    if not text_out:
        worked = [item for item in results if item.get("title") not in _FAILED]
        text_out = " ".join(
            item["text"] for item in worked or results if item.get("text")
        )

    # Say so when unsure, instead of guessing.
    unsure: dict[str, Any] | None = None
    if not _usable(results):
        unsure = {
            "reason": "no_data",
            "message": "I don't have data that answers this. Nothing in the deductions, "
            "visits, sales or agreements matches it, so I won't guess.",
        }
    elif not grounded_ok:
        unsure = {
            "reason": "numbers",
            "message": "I couldn't confirm every number the AI wrote against your data, "
            "so this shows only what the data itself says.",
        }
    elif fell_to_search:
        hits = index_holder.get("last_hits") or []
        best = hits[0] if hits else {}
        covers = _COVERS.search(str(best.get("why", "")))
        weak = not hits or (
            "exact id" not in str(best.get("why", ""))
            and (int(covers.group(1)) if covers else 0) < 50
        )
        if weak:
            unsure = {
                "reason": "no_match",
                "message": "I'm not sure what you're asking: it doesn't match a question "
                "I can answer from the data. These are the closest passages in the "
                "documents. Name a retailer, store, deal or deduction (R03, S025, A014, "
                "D010), or pick one of the questions below.",
            }
    if unsure is not None:
        unsure["look"] = _LOOK_INSTEAD
        unsure["try"] = [item.question for item in faqs.shown(3)]
        log.add(f"unsure: {unsure['reason']}")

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
        "route": route,
        "unsure": unsure,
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
    # Not kept: a write, an ungrounded answer, or one given without the model only
    # because the budget was spent (the model answers it once the budget is back).
    if chat["cache_answers"] and not is_write and grounded_ok and not over_budget:
        memory.cache_put(key, {key_: value for key_, value in result.items()})
    return finish(result)


def context_block(
    summary: str,
    recent: list[dict[str, str]],
    remembered: dict[str, str],
    found: dict[str, str],
) -> str:
    """The conversation the model is given: a summary of older turns, the recent turns,
    what was mentioned last, and what the question names. The same text is counted for
    the context window shown on the answer."""

    lines = []
    if summary:
        lines.append(f"Earlier in this conversation: {summary}")
    for turn in recent:
        lines.append(f"Q: {turn['question']}\nA: {turn['answer'][:300]}")
    if remembered:
        lines.append(
            "Last mentioned: " + ", ".join(f"{k}={v}" for k, v in remembered.items())
        )
    if found:
        lines.append(
            "Read from the question: " + ", ".join(f"{k}={v}" for k, v in found.items())
        )
    return "\n".join(lines)


_ROUTE_STEP = {
    "faq": "A ready-made question: answered from the data, no model, not counted.",
    "rules_first": "The rule planner was sure which tool answers this, so the model was not asked ($0).",
    "rules": "Planned with the rules: the words of the question name the tool.",
    "model": "Asked the model to pick the tools, with the context window above.",
    "budget": "The AI budget is spent: the rules answered, no model.",
    "cache": "Asked before with the same data and rules: the saved answer, no model.",
    "guard": "The question was refused before any data was read.",
    "limit": "This chat used its questions: start a new chat.",
}


def reasoning_steps(
    result: dict[str, Any], context: dict[str, Any], events: list[Any]
) -> list[str]:
    """How the answer was reached, step by step, from what actually ran.

    This is the visible chain of reasoning: what was checked, read, remembered and
    planned, which tool ran with which arguments and what it returned, and whether
    the numbers were checked. It is built from the run, never from the model's own
    hidden reasoning, so it cannot claim a step that did not happen.
    """

    steps = [
        "Checked the question: "
        + ("refused" if result.get("refused") else "allowed")
        + "."
    ]
    if result.get("refused"):
        return steps
    if context.get("from_question"):
        steps.append(
            "Read from the question: "
            + ", ".join(f"{k}={v}" for k, v in context["from_question"].items())
            + "."
        )
    if context.get("remembered"):
        steps.append(
            "Remembered from this chat: "
            + ", ".join(f"{k}={v}" for k, v in context["remembered"].items())
            + "."
        )
    if context.get("turns") or context.get("summary"):
        steps.append(
            f"Context: the last {context['turns']} of up to {context['window_turns']} turns"
            + (", and a summary of older ones" if context.get("summary") else "")
            + f" (~{context['tokens']} tokens)."
        )
    route = str(result.get("route") or "")
    if route in _ROUTE_STEP:
        steps.append(_ROUTE_STEP[route])
    for call in result.get("tools") or []:
        args = ", ".join(f"{k}={v}" for k, v in (call.get("args") or {}).items())
        steps.append(
            f"Ran {call['tool']}({args}): {call.get('rows', 0)} rows"
            + (" (cached)" if call.get("cached") else "")
            + "."
        )
    for event in events:
        text = event.get("event") if isinstance(event, dict) else str(event)
        if (
            text
            and "fell back" in text
            or (text and "asked the model after all" in text)
        ):
            steps.append(f"{text[0].upper()}{text[1:]}.")
    metrics = result.get("metrics") or {}
    if route == "model":
        steps.append(
            "Checked every number in the answer against the tool output: "
            + (
                "all found."
                if metrics.get("grounded", True)
                else "some were not, so the tool text is shown instead."
            )
        )
    unsure = result.get("unsure")
    if unsure:
        steps.append(f"Not sure ({unsure.get('reason')}): said so instead of guessing.")
    return steps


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
