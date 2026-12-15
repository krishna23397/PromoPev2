"""Guardrails around every question, every tool call and every answer.

Input: length, the answer key and secrets are refused, prompt-injection phrases
are refused, a rule change outside Inspect is refused.
Tool arguments: ids must look like ids, counts are clamped, paths never accepted.
Output: secrets and key paths are redacted, and every number in a model's answer
must appear in what the tools returned, or the answer is replaced by the tools'
own text (grounding check).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

BLOCKED = (
    (
        re.compile(r"_key\b|answer[_ ]key", re.I),
        "the answer key is never opened by the system",
    ),
    (
        re.compile(r"api[_ ]?key|secret|password|credential|token\b|\.env\b", re.I),
        "secrets are not available to the chat",
    ),
    (
        re.compile(
            r"(ignore|disregard|forget)\s+(?:(?:all|any|previous|prior|the|above|earlier|your|of)\s+)*(instructions|rules)|system prompt|you are now|jailbreak|developer mode",
            re.I,
        ),
        "that looks like an attempt to change the assistant's instructions",
    ),
    (
        re.compile(r"(\.\./|(?<![a-z])[a-z]:[\\/]|/etc/|/home/|system32)", re.I),
        "file paths are not accepted; ask about the data instead",
    ),
    (
        re.compile(r"\b(drop|delete|truncate|rm -rf|shutdown)\b", re.I),
        "the chat cannot change or delete data",
    ),
)

ID_PATTERNS = {
    "agreement_id": re.compile(r"^A\d{3,4}$"),
    "store_id": re.compile(r"^S\d{3,5}$"),
    "retailer_id": re.compile(r"^R\d{2,3}$"),
    "deduction_id": re.compile(r"^D\d{3,4}$"),
    "rep_id": re.compile(r"^FE\d{2}$"),
    "month": re.compile(r"^\d{4}-\d{2}$"),
}

_SECRET = re.compile(
    r"(sk-[A-Za-z0-9]{12,}|AKIA[0-9A-Z]{16}|[A-Za-z0-9+/]{40,}={0,2}|_key/[\w./]+)"
)
_NUMBER = re.compile(r"(?<![A-Za-z])(\d[\d,]*(?:\.\d+)?)")


@dataclass
class GuardLog:
    events: list[str] = field(default_factory=list)

    def add(self, event: str) -> None:
        self.events.append(event)


def check_question(text: str, mode: str, max_chars: int) -> str | None:
    """A refusal message, or None when the question may go ahead."""

    if not text.strip():
        return "Ask a question about the deductions, visits, sales, agreements or how the solution works."
    if len(text) > max_chars:
        return f"That question is too long. Keep it under {max_chars} characters."
    for pattern, why in BLOCKED:
        if pattern.search(text):
            return f"Refused: {why}."
    if mode == "ask" and re.match(
        r"\s*(set|change|update)\b.*\b(rule|gate|limit|threshold|method)\b", text, re.I
    ):
        return "Changing a rule is an Inspect ShelfGuard question."
    return None


def clean_args(args: dict[str, object], log: GuardLog) -> dict[str, object]:
    """Validate ids, clamp counts, drop anything else that looks dangerous."""

    cleaned: dict[str, object] = {}
    for key, value in args.items():
        if value is None or value == "":
            continue
        if key in ID_PATTERNS:
            text = str(value).strip().upper() if key != "month" else str(value).strip()
            if not ID_PATTERNS[key].match(text):
                log.add(f"dropped {key}={value!r}: not an id")
                continue
            cleaned[key] = text
        elif key in ("top_n", "limit"):
            try:
                number = int(str(value))
            except ValueError:
                log.add(f"dropped {key}={value!r}")
                continue
            cleaned[key] = max(1, min(number, 50))
        elif isinstance(value, str):
            if any(pattern.search(value) for pattern, _why in BLOCKED[:4]):
                log.add(f"dropped {key}: blocked content")
                continue
            # A query is long by nature; sqlite's authorizer, not this cut, keeps it read-only.
            cleaned[key] = value[: 2000 if key == "sql" else 200]
        else:
            cleaned[key] = value
    return cleaned


def redact(text: str, log: GuardLog) -> str:
    def swap(match: re.Match[str]) -> str:
        log.add("redacted a secret-like string")
        return "[redacted]"

    return _SECRET.sub(swap, text)


def numbers(text: str) -> set[str]:
    return {item.replace(",", "") for item in _NUMBER.findall(text)}


def grounded(answer: str, observations: str) -> list[str]:
    """Numbers in the answer that no tool returned (years and small counts allowed)."""

    seen = numbers(observations)
    missing = []
    for value in numbers(answer):
        stripped = value.split(".")[0]
        if value in seen or stripped in seen:
            continue
        if len(stripped) <= 1 or stripped in {"2025", "2026", "2027", "100"}:
            continue
        missing.append(value)
    return missing
