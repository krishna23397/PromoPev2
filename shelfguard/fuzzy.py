"""Fuzzy matching: read a deal reference the way a person would, with a confidence.

The rules (literal, normalized) read a code only when it is spelled as a code. A
person still recognises a deal when the note garbles it:

  A0O4, Aoo4, A-0-0-4      a code typed or scanned badly (O for 0, I or l for 1, S for 5)
  agrmt no. 4, deal #4     the agreement's number, without the A
  promo ...0966            the serial of a promo code
  nv r001 25 0966          a promo code broken into pieces

Each of the retailer's agreements is scored against the text: how closely a span of
the text spells one of its codes, or names its number or serial. The cited stores
and the month then confirm or weaken the reading. Every answer carries a
confidence from 0 to 1 and the evidence for it, so the router
(shelfguard/match_router.py) can tell a sure match from a guess.

This method never uses the answer key and has no per-line exceptions: the same
three readings apply to every line.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from shelfguard.matching import id_number, squeeze, structural_candidates
from shelfguard.models import AgreementView, Deduction

# Letters that are misread or mistyped for digits. Applied only where the code has
# a digit, so the letters of a code (the A of A004, the NV of NV-R001) stay letters.
OCR_DIGIT = {
    "O": "0",
    "Q": "0",
    "D": "0",
    "I": "1",
    "L": "1",
    "J": "1",
    "Z": "2",
    "S": "5",
    "G": "6",
    "T": "7",
    "B": "8",
}

# A span this close to a code counts as naming it; a lone best guess needs GUESS.
STRONG = 0.8
GUESS = 0.7

_INVOICE = re.compile(r"\binv(?:oice)?[\s#:.-]*[A-Z0-9][A-Z0-9-]*", re.IGNORECASE)
_ISO_DATE = re.compile(r"\b\d{4}-\d{1,2}(?:-\d{1,2})?\b")
_AMOUNT = re.compile(r"(?:₹|\brs\.?|\binr)\s*[\d,]+(?:\.\d+)?", re.IGNORECASE)
_TOKEN = re.compile(r"[A-Za-z0-9|!]+")

_NUMBER_WORDS = {
    word: index
    for index, word in enumerate(
        [
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
            "thirteen",
            "fourteen",
            "fifteen",
            "sixteen",
            "seventeen",
            "eighteen",
            "nineteen",
            "twenty",
        ]
    )
}
_KEYWORD = (
    r"(?:agreement|agreemnt|agrement|agrmnt|agrmt|agmt|agr|deal|contract|scheme|"
    r"promo|promotion|ref|reference|no|num|number|#)"
)
# "agrmt no. 4", "deal #12", "contract number 7", "scheme four"
_NUMBER_REF = re.compile(
    rf"(?<![A-Za-z0-9]){_KEYWORD}\.?\s*(?:no\.?|num\.?|number|#)?\s*[:#-]?\s*"
    rf"(?P<n>\d{{1,4}}|{'|'.join(_NUMBER_WORDS)})(?![A-Za-z0-9])",
    re.IGNORECASE,
)
# "promo ...0966", "code ending 0966", "serial 0966"
_SERIAL_REF = re.compile(
    r"(?:\.{2,}|…|\bending(?:\s+in)?|\blast\s+4|\bserial|\bcode|\bpromo)\s*[:#-]?\s*(?P<s>\d{4})\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Reading:
    """One agreement the text seems to name, and how."""

    agreement_id: str
    score: float
    how: str  # code | number | serial | structure
    span: str
    position: int


@dataclass
class FuzzyMatch:
    agreement_ids: list[str]
    confidence: float
    evidence: str
    readings: list[Reading] = field(default_factory=list)
    # True when the text tries to name a deal (a code-like span, a number or a serial),
    # whether or not the reading is sure. The router uses it: a garbled name is where
    # the rules fail and a model can help.
    names_something: bool = False
    # The retailer's deals that cover every cited store and the month
    fits: list[str] = field(default_factory=list)


# Pieces of a promo code with no serial beside them ("NV R007 26", "PC-"): the note
# tries to name a deal even when no reading can finish the code.
# A piece of a promo code ("NV R007", "PC-"): capitals, so "for 11" is not one.
_PROMO_FRAGMENT = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Z]{2}[\s-]?R[\s-]?\d{3}(?![A-Za-z0-9])|PC[\s-])"
)


def _clean(text: str) -> str:
    """Remove the parts that look like codes but are not deals: invoices, ISO dates, amounts."""

    for pattern in (_INVOICE, _ISO_DATE, _AMOUNT):
        text = pattern.sub(" ", text)
    return text


def _forms(agreement: AgreementView) -> list[str]:
    """The squeezed spellings of an agreement's codes: A004, the promo code."""

    forms = [squeeze(agreement.agreement_id)]
    if agreement.promo_code:
        forms.append(squeeze(agreement.promo_code))
    return [form for form in forms if form]


def _serial(agreement: AgreementView) -> str:
    digits = re.findall(r"\d+", agreement.promo_code or "")
    return digits[-1] if digits and len(digits[-1]) == 4 else ""


def code_similarity(candidate: str, code: str) -> float:
    """How closely a squeezed span spells a squeezed code, 0..1.

    Same length: count the positions that differ, where a letter that is a common
    misreading of the code's digit counts as a near match. A digit where the code
    has another digit is a different code, never a typo: under the binding rule a
    code this retailer does not have means no agreement (NV-R004-26-2643 is not
    NV-R004-26-4643). Other lengths: only zero padding may differ (A0004 = A004).
    """

    if not candidate or not code:
        return 0.0
    if candidate == code:
        return 1.0
    # The leading letter says what kind of id it is: S0019 is a store and 2025 a year,
    # never deal A001 or A025. A code that starts with a letter is read only from a
    # span that starts with the same letter.
    if code[0].isalpha() and candidate[0] != code[0]:
        return 0.0
    if len(candidate) == len(code):
        cost = 0.0
        for got, want in zip(candidate, code, strict=True):
            if got == want:
                continue
            if want.isdigit() and OCR_DIGIT.get(got) == want:
                cost += 0.15
            elif got.isdigit() and want.isdigit():
                return 0.0
            else:
                cost += 1.0
        return max(0.0, 1.0 - cost / len(code))
    if abs(len(candidate) - len(code)) > 2:
        return 0.0
    folded = candidate[0] + "".join(OCR_DIGIT.get(char, char) for char in candidate[1:])
    lead_got = re.match(r"[A-Z]*", folded)
    lead_want = re.match(r"[A-Z]*", code)
    prefix_got = lead_got.group(0) if lead_got else ""
    prefix_want = lead_want.group(0) if lead_want else ""
    rest_got = folded[len(prefix_got) :]
    rest_want = code[len(prefix_want) :]
    if (
        prefix_got == prefix_want
        and rest_got.isdigit()
        and rest_want.isdigit()
        and rest_got.lstrip("0") == rest_want.lstrip("0")
    ):
        return 0.9
    return 0.0


def _spans(text: str) -> list[tuple[str, str, int, int, int]]:
    """Spans of one to eight neighbouring tokens, squeezed.

    Each is (squeezed, as written, position, first token, last token). Joining
    neighbours reads a code broken into pieces ("nv r001 25 0966"). A span must
    hold a digit, or it is a word and not a code.
    """

    tokens = [(m.group(0), m.start()) for m in _TOKEN.finditer(text)]
    spans: list[tuple[str, str, int, int, int]] = []
    for start in range(len(tokens)):
        joined = ""
        for end in range(start, min(start + 8, len(tokens))):
            joined += tokens[end][0].upper().replace("|", "I").replace("!", "I")
            if not 3 <= len(joined) <= 16:
                continue
            if not any(char.isdigit() for char in joined):
                continue
            written = text[tokens[start][1] : tokens[end][1] + len(tokens[end][0])]
            spans.append((joined, written, tokens[start][1], start, end))
    return spans


def readings(text: str, agreements: Sequence[AgreementView]) -> list[Reading]:
    """Every agreement the text seems to name, best reading per agreement."""

    cleaned = _clean(text or "")
    best: dict[str, Reading] = {}

    def keep(reading: Reading) -> None:
        held = best.get(reading.agreement_id)
        if held is None or reading.score > held.score:
            best[reading.agreement_id] = reading

    # A span names at most one deal: the one it spells best. Two deals that read
    # equally well from one span are ambiguous, so both are kept at a lower score.
    # Each word belongs to one reading: the best readings take their words first, so
    # "A-001, 12/2025" reads A001 and the "12" is not glued on to read another deal.
    forms = [(agreement, _forms(agreement)) for agreement in agreements]
    found: list[tuple[float, int, int, str, int, list[AgreementView]]] = []
    for squeezed, written, position, first, last in _spans(cleaned):
        scored = [
            (max(code_similarity(squeezed, form) for form in codes), agreement)
            for agreement, codes in forms
            if codes
        ]
        top = max((score for score, _ in scored), default=0.0)
        if top < GUESS:
            continue
        winners = [agreement for score, agreement in scored if score == top]
        score = top if len(winners) == 1 else top * 0.8
        found.append((score, first, last, written, position, winners))
    taken: set[int] = set()
    for score, first, last, written, position, winners in sorted(
        found, key=lambda item: (-item[0], item[2] - item[1], item[1])
    ):
        words = set(range(first, last + 1))
        if words & taken:
            continue
        taken |= words
        for agreement in winners:
            keep(Reading(agreement.agreement_id, score, "code", written, position))

    by_number = {id_number(a.agreement_id): a for a in agreements}
    for match in _NUMBER_REF.finditer(cleaned):
        raw = match.group("n").lower()
        number = _NUMBER_WORDS.get(raw)
        number = number if number is not None else int(raw)
        agreement = by_number.get(number)
        if agreement is not None:
            score = 0.9 if raw.isdigit() else 0.85
            keep(
                Reading(
                    agreement.agreement_id,
                    score,
                    "number",
                    match.group(0),
                    match.start(),
                )
            )

    by_serial: dict[str, list[AgreementView]] = {}
    for agreement in agreements:
        serial = _serial(agreement)
        if serial:
            by_serial.setdefault(serial, []).append(agreement)
    for match in _SERIAL_REF.finditer(cleaned):
        found = by_serial.get(match.group("s"), [])
        if len(found) == 1:
            keep(
                Reading(
                    found[0].agreement_id, 0.85, "serial", match.group(0), match.start()
                )
            )
    return sorted(best.values(), key=lambda item: (item.position, -item.score))


def fuzzy_match(
    deduction: Deduction, text: str, agreements: Sequence[AgreementView]
) -> FuzzyMatch:
    """The agreements this note most likely names, with a confidence and the evidence."""

    own = [a for a in agreements if a.retailer_id == deduction.retailer_id]
    found = readings(text, own)
    fits = {a.agreement_id for a in structural_candidates(deduction, own)}
    cleaned = _clean(text or "")
    names_something = (
        bool(found)
        or bool(_NUMBER_REF.search(cleaned))
        or bool(_PROMO_FRAGMENT.search(cleaned))
    )

    # The stores and month confirm a reading, or weaken it a little: a deal that does
    # not cover the cited stores can still be the one named (that is the "wrong
    # stores" finding), so it is not thrown out.
    adjusted = [
        Reading(
            item.agreement_id,
            min(1.0, item.score + 0.05)
            if item.agreement_id in fits
            else item.score * 0.9,
            item.how,
            item.span,
            item.position,
        )
        for item in found
    ]
    strong = [item for item in adjusted if item.score >= STRONG]
    if strong:
        ids = list(dict.fromkeys(item.agreement_id for item in strong))
        confidence = min(item.score for item in strong)
        evidence = "; ".join(
            f"'{item.span.strip()}' reads as {item.agreement_id} ({item.how}, {item.score:.2f})"
            for item in strong
        )
        return FuzzyMatch(
            ids, round(confidence, 3), evidence, adjusted, True, sorted(fits)
        )
    if adjusted:
        top = max(adjusted, key=lambda item: item.score)
        if top.score >= GUESS:
            return FuzzyMatch(
                [top.agreement_id],
                round(top.score * 0.8, 3),
                f"best guess: '{top.span.strip()}' is close to {top.agreement_id} ({top.score:.2f})",
                adjusted,
                True,
                sorted(fits),
            )

    structural = structural_candidates(deduction, own)
    if len(structural) == 1:
        return FuzzyMatch(
            [structural[0].agreement_id],
            0.6,
            f"no deal named; {structural[0].agreement_id} is the only deal covering the stores and month",
            adjusted,
            names_something,
            sorted(fits),
        )
    if structural:
        return FuzzyMatch(
            [structural[0].agreement_id],
            0.4,
            f"no deal named; {len(structural)} deals cover the stores and month, took the smallest",
            adjusted,
            names_something,
            sorted(fits),
        )
    return FuzzyMatch(
        [],
        0.0,
        "no deal named and none covers the stores",
        adjusted,
        names_something,
        sorted(fits),
    )
