"""Ready-made questions and answers, worked out from the data with no model ($0).

Each FAQ names the tool that answers it, so its answer is the same one Ask
ShelfGuard gives, on the same data and the same master filter. The Playground
shows the first `chat.faq_count` of them on its start screen, answered already;
asking one (or typing it word for word) is answered by its tool, costs nothing and
does not count against the chat's question limit.

The order matters: the first ten cover every topic once (compliance, disputes,
analyst review, money deducted over the fee, agreements, AI cost, stock, visits),
so the default count of 10 shows each of them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Faq:
    id: str
    topic: str
    question: str
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    # Answered afresh every time (it reads what the assistant has spent so far)
    live: bool = False


FAQS: list[Faq] = [
    Faq(
        "compliance-stores",
        "Compliance",
        "Which stores miss compliance most?",
        "noncompliant_stores",
        {"top_n": 10},
    ),
    Faq("disputes", "Disputes", "How much did we dispute, and why?", "dispute_summary"),
    Faq(
        "analyst",
        "Analyst review",
        "What is waiting for a person?",
        "analyst_queue",
        {"top_n": 10},
    ),
    Faq(
        "over-fee",
        "Deducted over the fee",
        "Which retailers deducted more than the agreed fee?",
        "partial_disputes",
    ),
    Faq(
        "amended",
        "Agreements",
        "Which agreements were amended, and what changed?",
        "amendment_changes",
    ),
    Faq(
        "model-cost",
        "AI usage",
        "What has the AI cost so far?",
        "model_cost",
        live=True,
    ),
    Faq(
        "stock",
        "On the shelf",
        "Which shops run out of stock most?",
        "out_of_stock",
        {"top_n": 10},
    ),
    Faq(
        "visits",
        "Field execution",
        "Which stores get the fewest store visits?",
        "store_visits",
        {"top_n": 10},
    ),
    Faq(
        "compliance-retailers",
        "Compliance",
        "Which retailers have the lowest compliance?",
        "retailer_compliance",
        {"top_n": 10},
    ),
    Faq(
        "reps",
        "Field execution",
        "Which field executives make the best store visits?",
        "field_executives",
        {"top_n": 10},
    ),
    Faq("quality", "Data quality", "How clean is the data?", "data_quality"),
    Faq(
        "amendment-gaps",
        "Agreements",
        "Which amendments are missing mandatory fields?",
        "amendment_gaps",
    ),
]

BY_ID = {faq.id: faq for faq in FAQS}

# Other wordings of a FAQ, and the Playground's starter questions that a FAQ answers
_ALIASES = {
    "dispute summary": "disputes",
    "what needs a person": "analyst",
    "what is the model cost": "model-cost",
    "how is data quality looking for this data": "quality",
}


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


_INDEX = {_norm(faq.question): faq for faq in FAQS} | {
    _norm(alias): BY_ID[faq_id] for alias, faq_id in _ALIASES.items()
}


def shown(count: int) -> list[Faq]:
    return FAQS[: max(0, count)]


def match(question: str) -> Faq | None:
    """The FAQ a question asks, word for word (case and punctuation aside)."""
    return _INDEX.get(_norm(question))
