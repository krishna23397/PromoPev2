"""Choose the tools for a question.

With a model: a tool-calling loop. The model sees the catalog of tools allowed in
this mode (one line each), the memory summary and the question, and replies one
JSON step at a time: call a tool, or answer. Tool results go back compacted (a
title, a sentence and at most N rows as CSV), so tokens stay low.

With no model: a rule planner. Slots (ids, top N, a retailer name, a file) are
read off the question, follow-ups ("that store", "and for R03?") are filled from
memory, and tools are scored by their keywords.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from contract.model import BudgetExceeded, Message, Model, ModelError
from shelfguard.assistant.tools import BY_NAME, REGISTRY, catalog

PROMPT_VERSION = "planner-v5"

_IDS = {
    "deduction_id": re.compile(r"\bD[\s-]?(\d{1,4})\b", re.I),
    "agreement_id": re.compile(r"\bA[\s-]?(\d{1,4})\b", re.I),
    "store_id": re.compile(r"\bS[\s-]?(\d{1,5})\b", re.I),
    "retailer_id": re.compile(r"\bR[\s-]?(\d{1,3})\b", re.I),
    "rep_id": re.compile(r"\bFE[\s-]?(\d{2})\b", re.I),
}
_PREFIX = {
    "deduction_id": "D",
    "agreement_id": "A",
    "store_id": "S",
    "retailer_id": "R",
    "rep_id": "FE",
}
_TOP = re.compile(r"\b(?:top|best|worst|first)\s+(\d{1,2})\b", re.I)
_FOLLOW = re.compile(
    r"\b(that|this|same|it|those|them)\b|^\s*(and|what about|how about)\b", re.I
)
_FILES = ("visits", "sales", "agreements", "deductions", "stores", "products")


# Digits after the prefix in the first generator's ids. Data with other widths
# (S0001, R001) passes its own, learned from the files (Data.id_widths).
DEFAULT_WIDTHS = {
    "deduction_id": 3,
    "agreement_id": 3,
    "store_id": 3,
    "retailer_id": 2,
    "rep_id": 2,
}


def slots(
    text: str,
    retailers: dict[str, str],
    memory: dict[str, str],
    widths: dict[str, int] | None = None,
) -> dict[str, Any]:
    found: dict[str, Any] = {}
    width_of = {**DEFAULT_WIDTHS, **(widths or {})}
    for kind, pattern in _IDS.items():
        match = pattern.search(text)
        if match:
            found[kind] = f"{_PREFIX[kind]}{int(match.group(1)):0{width_of[kind]}d}"
    lowered = text.lower()
    for retailer_id, name in retailers.items():
        if name and name.lower() in lowered:
            found.setdefault("retailer_id", retailer_id)
    top = _TOP.search(text)
    if top:
        found["top_n"] = int(top.group(1))
    for name in _FILES:
        if name in lowered:
            found["file"] = name
            break
    if _FOLLOW.search(text):
        for kind in ("deduction_id", "agreement_id", "store_id", "retailer_id"):
            if kind not in found and kind in memory:
                found[kind] = memory[kind]
    return found


_ID_TOOLS = (
    ("deduction_id", "deduction_detail"),
    ("agreement_id", "agreement_terms"),
    ("store_id", "store_profile"),
)


@dataclass
class Plan:
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    planner: str = "rules"


def rule_plan(
    text: str, mode: str, found: dict[str, Any], previous_tool: str = ""
) -> Plan:
    lowered = f" {text.lower()} "
    if mode == "inspect":
        setter = re.match(r"\s*set\s+([\w.]+)\s*(?:=|to)?\s*(.+?)\s*$", text, re.I)
        if setter:
            return Plan(
                [("set_rule", {"key": setter.group(1), "value": setter.group(2)})]
            )
    scored: list[tuple[int, str]] = []
    for tool in REGISTRY:
        if not tool.allowed(mode) or tool.writes:
            continue
        hits = sum(len(word) for word in tool.keywords if word in lowered)
        if hits:
            scored.append((hits, tool.name))
    scored.sort(key=lambda item: -item[0])
    calls: list[tuple[str, dict[str, Any]]] = [
        (name, dict(found)) for _score, name in scored[:2]
    ]
    # A named id beats a document search: "what does A29 say" wants A029's terms.
    by_id = next(
        (tool for kind, tool in _ID_TOOLS if kind in found),
        None,
    )
    if by_id and (not calls or calls[0][0] == "search"):
        calls = [(by_id, dict(found))]
    previous = BY_NAME.get(previous_tool)
    if (
        not calls
        and previous is not None
        and previous.allowed(mode)
        and not previous.writes
        and _FOLLOW.search(text)
    ):
        return Plan([(previous.name, dict(found))], "rules (follow-up)")
    if not calls:
        calls.append(("search", {"query": text}))
    if calls[0][0] == "search":
        calls[0] = (
            "search",
            {"query": text, **{k: v for k, v in found.items() if k == "top_n"}},
        )
    return Plan(calls, "rules")


class Step(BaseModel):
    thought: str = ""
    tool: str = Field(description="a tool name, or 'answer'")
    args: dict[str, Any] = Field(default_factory=dict)
    answer: str = ""


def system_prompt(mode: str, data: Any = None) -> str:
    who = (
        "You are Ask PromoPe, the analyst for a CPG trade-promotion team (key account managers, revenue analysts). "
        "You answer business questions about retailer deductions, promotion agreements, store visits, sales and disputes."
        if mode == "ask"
        else "You are Inspect PromoPe, the guide for the engineering team: how ShelfGuard is built, its rules, "
        "data quality, techniques, cost, security and where it is agentic."
    )
    return (
        f"{who}\n"
        "Use the tools; never answer from memory. Call the fewest tools that answer the question. "
        "Quote numbers exactly as a tool returned them. Say which file or record an answer comes from. "
        "Work like a researcher: pick the data tool that fits; if none does, write one query_data SELECT over the "
        "tables and read the rows; if the rows raise a follow-up, query again. Use search only for the wording of "
        "an agreement or the project docs, never to count or list shops, deals or deductions. "
        "When the answer is a list, name the items (ids and names), not only a count. "
        "The desk draws charts from the tool rows; never draw a chart in text. "
        "Quote numbers as the rows give them; do not work out new percentages. "
        "If the data has nothing on the question (for example no sales per field executive), say so plainly "
        "instead of guessing. Keep the answer under 120 words.\n"
        f"Tools:\n{catalog(mode, data)}\n"
        'Reply with one JSON step: {"thought": "...", "tool": "<tool>", "args": {...}} to call a tool, '
        'or {"tool": "answer", "answer": "..."} when you can answer.'
    )


def compact(result: dict[str, Any], rows: int) -> str:
    """A tool result as the model sees it: title, sentence, at most `rows` rows as CSV."""

    lines = [f"{result['title']}: {result['text']}"]
    table = result.get("rows") or []
    if table:
        keys = list(table[0].keys())[:7]
        lines.append(f"rows ({min(rows, len(table))} of {len(table)}):")
        lines.append(",".join(keys))
        for row in table[:rows]:
            lines.append(
                ",".join(str(row.get(key, ""))[:60].replace(",", ";") for key in keys)
            )
    return "\n".join(lines)


@dataclass
class ModelTurn:
    answer: str = ""
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    results: list[dict[str, Any]] = field(default_factory=list)
    usage: dict[str, Any] = field(
        default_factory=lambda: {
            "calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
        }
    )
    error: str = ""


def model_loop(
    model: Model,
    mode: str,
    question: str,
    context: str,
    run_tool: Any,
    *,
    max_tool_calls: int,
    rows_to_model: int,
    data: Any = None,
) -> ModelTurn:
    turn = ModelTurn()
    messages: list[Message] = [
        Message(role="system", content=system_prompt(mode, data)),
        Message(
            role="user",
            content=(
                f"{context}\n\nQuestion: {question}"
                if context
                else f"Question: {question}"
            ),
        ),
    ]
    for step_number in range(max_tool_calls + 1):
        last = step_number == max_tool_calls
        if last:
            messages.append(
                Message(role="user", content="No more tool calls. Answer now.")
            )
        try:
            reply = model.complete(
                messages,
                schema=Step,
                max_tokens=500,
                purpose=f"chat step {step_number + 1}",
            )
        except (BudgetExceeded, ModelError) as exc:
            turn.error = str(exc)
            return turn
        for call in reply.calls:
            turn.usage["calls"] += 1
            turn.usage["input_tokens"] += call.input_tokens
            turn.usage["output_tokens"] += call.output_tokens
            turn.usage["cost_usd"] += call.cost_usd
        step = reply.parsed
        messages.append(Message(role="assistant", content=reply.text))
        if step.tool == "answer" or last:
            turn.answer = step.answer.strip()
            return turn
        tool = BY_NAME.get(step.tool)
        if tool is None or not tool.allowed(mode):
            messages.append(
                Message(
                    role="user", content=f"{step.tool} is not a tool you may use here."
                )
            )
            continue
        result = run_tool(step.tool, step.args)
        turn.calls.append((step.tool, step.args))
        turn.results.append(result)
        messages.append(
            Message(
                role="user",
                content=f"Result of {step.tool}:\n{compact(result, rows_to_model)}",
            )
        )
    return turn
