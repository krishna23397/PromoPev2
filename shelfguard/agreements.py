"""Read agreement markdown, including amendments, into effective terms."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from shelfguard.models import AgreementView
from shelfguard.standardize import (
    DEFAULT_DATE_ORDER,
    find_dates,
    parse_money,
    parse_percent,
)

_TERM = re.compile(r"^-\s+([a-z0-9_]+):\s*(.*)$", re.IGNORECASE)
_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")

# Canonical keys, as the old "- key: value" files wrote them.
CANONICAL = (
    "agreement_id",
    "retailer_id",
    "promo_code",
    "mechanic",
    "start_date",
    "end_date",
    "monthly_fee_inr",
    "compliance_threshold_pct",
    "shelf_share_pct",
    "stores",
    "products",
    "cluster",
)

AGREEMENT_FILE = re.compile(r"A\d{3,4}", re.IGNORECASE)
AMENDMENT_FILE = re.compile(r"(A\d{3,4})_amend_(\d+)", re.IGNORECASE)
_STORE_ID = re.compile(r"\bS\d{3,5}\b")
_PRODUCT_ID = re.compile(r"\bP\d{3,5}\b")
# A sentence that states the covered range by name ("The covered products are
# Ravenfield beverages", "It covers all Crestmoor products", "the whole Sunvale range").
_RANGE_WORDS = re.compile(r"\b(products?|range|included|covers?|covered)\b", re.I)
_CLUSTER = re.compile(r"\bcluster\s+([A-Z]\d{2,4}-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)")
_PROMO = re.compile(r"\b[A-Z]{2,}-R\d{2,4}-\d{2}-\d{3,5}\b|\bPC-\d{4}\b")
_RETAILER = re.compile(r"(?<![\w-])R\d{2,4}\b")
_NAMED_AGREEMENT = re.compile(r"\bagreement\s+(A\d{3,4})\b", re.IGNORECASE)
_SIGNED = re.compile(r"\b(signed|dated|date of issue|issued on|signature)\b", re.I)
_TERM_WORDS = re.compile(
    r"\b(term|valid|validity|period|runs?|dates|through|until)\b", re.IGNORECASE
)
_RETAILER_WORDS = re.compile(
    r"\b(retailer|counterparty|customer|partner|agreed with|between)\b", re.I
)
_MECHANIC_LABEL = re.compile(
    r"^(execution|mechanic|activity|promotion type)$|^the retailer will\b", re.I
)
# Phrase -> mechanic. A line may name more than one; the agreement keeps them all.
MECHANIC_WORDS: dict[str, tuple[str, ...]] = {
    "price_cut": (
        "price cut",
        "promotional price",
        "price reduction",
        "price tag",
        "promo price",
        "price off",
        "tpr",
    ),
    "display": ("display", "end-cap", "end cap", "endcap", "gondola", "floor stand"),
    "shelf_placement": (
        "shelf placement",
        "eye level",
        "facings",
        "planogram",
        "shelf space",
        "shelf share",
    ),
}


def mechanics_in(text: str) -> list[str]:
    lowered = f" {text.lower()} "
    found = []
    for mechanic, words in MECHANIC_WORDS.items():
        if any(
            re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", lowered)
            for word in words
        ):
            found.append(mechanic)
    return found


def _parse_date(value: str) -> date | None:
    match = _DATE.search(value or "")
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _parse_int(value: str) -> int | None:
    digits = re.sub(r"[^\d]", "", value or "")
    if not digits:
        return None
    return int(digits)


def _lines(text: str) -> list[tuple[str, str, str]]:
    """(quote, label, value) per line: table rows, numbered or bulleted items, prose."""

    out: list[tuple[str, str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or re.fullmatch(r"\|?[\s:|-]+\|?", line):
            continue
        if line.startswith("#"):
            out.append((line, "", line.lstrip("# ")))
            continue
        if line.startswith("|"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if len(cells) >= 2 and not (
                cells[0].lower() == "term" and cells[1].lower() == "detail"
            ):
                out.append((line, cells[0], " ".join(cells[1:])))
            continue
        line = re.sub(r"^(\d+[.)]|[-*\u2022])\s+", "", line)
        labelled = re.match(r"^([A-Za-z][A-Za-z_ ()/-]{1,40}):\s*(.+)$", line)
        if labelled:
            out.append((raw.strip(), labelled.group(1).strip(), labelled.group(2)))
        else:
            out.append((raw.strip(), "", line))
    return out


def _old_format(text: str) -> tuple[dict[str, str], dict[str, str]] | None:
    """The first generator's `- key: value` Terms section, read as written."""

    body = text.split("## Terms", 1)[1] if "## Terms" in text else text
    data: dict[str, str] = {}
    quotes: dict[str, str] = {}
    for raw in body.splitlines():
        match = _TERM.match(raw.strip())
        if match and match.group(1).lower() in CANONICAL + ("amendment",):
            data[match.group(1).lower()] = match.group(2).strip()
            quotes[match.group(1).lower()] = raw.strip()
    return (data, quotes) if data else None


_SENTENCE = re.compile(r"(?<=[.;!?])\s+(?=[A-Z(])")
_CODE_LABEL = re.compile(
    r"\bcode\s*(?:is\s+|:\s*)?([A-Za-z]{2,6}-?\d{3,6})\b"
    r"|\bcode\b[^.]{0,40}?\b([A-Z]{2,6}-?\d{3,6})\b",
    re.I,
)
_START_WORDS = re.compile(
    r"\b(starts?|started|begins?|commenc\w*|effective|from)\b", re.I
)
_END_WORDS = re.compile(r"\b(ends?|ended|expir\w*|until|till|closes?)\b", re.I)
_FEE_WORDS = re.compile(r"\b(fee|per month|monthly|a month|claim)\b", re.I)
_COMPLY = re.compile(r"complian|\bcomply\b|\baccepted\b", re.I)
_MECHANIC_SENTENCE = re.compile(
    r"\bmechanics?\b|\bexecution\b|promotion type|^the retailer will\b"
    r"|\bretailer (?:will )?(?:deliver|provide|offer|run|put)s?\b|in return for the fee",
    re.I,
)
_BARE_AMOUNT = re.compile(
    r"(?<![\w/.-])(\d{1,3}(?:,\d{2,3})+|\d{4,})(?:\.\d+)?(?![\w/-])"
)


def _bare_fee(sentence: str) -> int | None:
    """A fee written without Rs or INR, in a sentence that says it is a fee."""

    for match in _BARE_AMOUNT.finditer(sentence):
        number = match.group(0).replace(",", "")
        if (
            "," not in match.group(0)
            and len(number.split(".")[0]) == 4
            and 1900 <= int(number.split(".")[0]) <= 2100
        ):
            continue  # a year
        return round(float(number))
    return None


def _read_sentence(
    whole: str,
    label: str,
    value: str,
    quote: str,
    date_order: str,
    put: Callable[[str, str, str], None],
    data: dict[str, str],
    mechanics: list[str],
    bad: list[str],
    quotes: dict[str, str],
) -> None:
    """Every term one sentence states. A sentence may state several."""

    dates = find_dates(value, date_order)
    bad += [item.raw for item in dates if not item.valid]
    if _SIGNED.search(label or whole) and dates and not _TERM_WORDS.search(label):
        if dates[0].valid:
            put("signed_date", str(dates[0].first()), quote)
        return
    promo = _PROMO.search(value) or _CODE_LABEL.search(value)
    if promo:
        code = next((group for group in promo.groups() if group), promo.group(0))
        put("promo_code", code.upper(), quote)
    stores = _STORE_ID.findall(value)
    cluster = _CLUSTER.search(value)
    if stores:
        put("stores", "|".join(dict.fromkeys(stores)), quote)
        data.pop("cluster", None)
    elif cluster:
        put("cluster", cluster.group(1), quote)
        data.pop("stores", None)
    products = _PRODUCT_ID.findall(value)
    if products:
        put("products", "|".join(dict.fromkeys(products)), quote)
    lowered = whole.lower()
    percent = parse_percent(value)
    if percent is not None and _COMPLY.search(lowered):
        put("compliance_threshold_pct", str(percent), quote)
    elif percent is not None and re.search(r"shelf|facings|category space", lowered):
        put("shelf_share_pct", str(percent), quote)
    fee = parse_money(value)
    if fee is None and _FEE_WORDS.search(whole) and not promo and percent is None:
        fee = _bare_fee(value)
    if fee is not None:
        put("monthly_fee_inr", str(fee), quote)
    valid = [item for item in dates if item.valid]
    if valid and len(dates) == len(valid):
        if len(valid) >= 2:
            put("start_date", str(valid[0].first()), quote)
            put("end_date", str(valid[-1].last()), quote)
        elif _START_WORDS.search(whole) and not _END_WORDS.search(whole):
            put("start_date", str(valid[0].first()), quote)
        elif _END_WORDS.search(whole) and not _START_WORDS.search(whole):
            put("end_date", str(valid[0].last()), quote)
        elif _TERM_WORDS.search(whole):
            put("start_date", str(valid[0].first()), quote)
            put("end_date", str(valid[0].last()), quote)
    retailer = _RETAILER.search(value)
    if retailer and (_RETAILER_WORDS.search(whole) or "retailer_id" not in data):
        put("retailer_id", retailer.group(0), quote)
    if _MECHANIC_LABEL.search(label) or _MECHANIC_SENTENCE.search(whole):
        found = mechanics_in(value)
        if found:
            mechanics.extend(m for m in found if m not in mechanics)
            quotes["mechanic"] = quote


def parse_terms(
    text: str, date_order: str = DEFAULT_DATE_ORDER
) -> tuple[dict[str, str], dict[str, str]]:
    """The standardized terms of one document, and the line each came from.

    Values come back canonical: ISO dates, integer rupees and percent, pipe lists.
    `bad_dates` lists dates as written that cannot exist; `signed_date` is kept
    for amendment order and checks. Later lines win.
    """

    old = _old_format(text)
    if old is not None:
        return old
    data: dict[str, str] = {}
    quotes: dict[str, str] = {}
    mechanics: list[str] = []
    bad: list[str] = []

    def put(key: str, value: str, quote: str) -> None:
        data[key] = value
        quotes[key] = quote

    for quote, label, value in _lines(text):
        named = _NAMED_AGREEMENT.search(f"{label} {value}")
        if named and "agreement_id" not in data:
            put("agreement_id", named.group(1).upper(), quote)
        if quote.startswith("#"):
            continue
        # Prose packs several terms into one line: read it a sentence at a time.
        for number, sentence in enumerate(_SENTENCE.split(value)):
            _read_sentence(
                f"{label} {sentence}".strip() if number == 0 else sentence,
                label if number == 0 else "",
                sentence,
                quote,
                date_order,
                put,
                data,
                mechanics,
                bad,
                quotes,
            )
    if mechanics:
        data["mechanic"] = "+".join(mechanics)
    if bad:
        data["bad_dates"] = "|".join(bad)
    return data, quotes


def _stores_from(value: str) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.split("|") if part.strip()]


# Without these the checks cannot run at all, so the agreement goes to REVIEW DATA
# whatever the quality gate says. Other required fields (rules.yaml) are only flagged.
NEEDED_TO_CHECK = (
    "retailer_id",
    "mechanic",
    "start_date",
    "end_date",
    "monthly_fee_inr",
    "compliance_threshold_pct",
    "stores",
)


@dataclass(frozen=True)
class Incomplete:
    """An agreement that could not be read whole: what is missing, and how to find its lines."""

    agreement_id: str
    missing: tuple[str, ...]
    retailer_id: str = ""
    promo_code: str = ""


@dataclass
class AgreementRead:
    views: list[AgreementView] = field(default_factory=list)
    incomplete: dict[str, Incomplete] = field(default_factory=dict)
    # agreement id -> terms the model located because the rules could not read them
    model_read: dict[str, list[str]] = field(default_factory=dict)


# (agreement id, its text with amendments, missing terms) -> {term: (value, line)}
Extractor = Callable[[str, str, list[str]], dict[str, tuple[str, str]]]


def rules_date_order() -> str:
    """`standardize.date_order` from usecase/rules.yaml, for readers outside the pipeline."""

    from shelfguard.rules_config import load_rules

    return str(load_rules()["standardize"]["date_order"])


def load_agreements(
    folder: Path, stores: list[dict], date_order: str | None = None
) -> list[AgreementView]:
    """Load `agreements/*.md`. Amendments replace the terms they state; the highest number wins.

    With no date order given, the one in usecase/rules.yaml is used.
    """

    return read_folder(folder, stores, date_order).views


def _catalogue(folder: Path) -> list[dict[str, str]]:
    """products.csv beside the agreements folder, for agreements that name a range."""

    import csv

    path = folder.parent / "products.csv"
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def read_folder(
    folder: Path, stores: list[dict], date_order: str | None = None
) -> AgreementRead:
    date_order = date_order or rules_date_order()
    files = sorted(path for path in folder.glob("*.md") if path.is_file())
    return read_agreements(
        [{"id": path.stem, "text": path.read_text(encoding="utf-8")} for path in files],
        stores,
        date_order,
        products=_catalogue(folder),
    )


def range_products(
    texts: list[str], products: Sequence[Mapping[str, Any]]
) -> tuple[str, str] | None:
    """Products named as a brand and, if given, its categories: ("P001|P007", quote).

    The latest document that names a range wins (an amendment over the base).
    """

    by_brand: dict[str, list[Mapping[str, Any]]] = {}
    for row in products:
        brand = str(row.get("brand") or "").strip()
        if brand and row.get("product_id"):
            by_brand.setdefault(brand, []).append(row)
    if not by_brand:
        return None
    brands = sorted(by_brand, key=len, reverse=True)
    for text in reversed(texts):
        for sentence in _SENTENCE.split(text.replace("\n", " ")):
            if not _RANGE_WORDS.search(sentence):
                continue
            brand = next(
                (
                    b
                    for b in brands
                    if re.search(rf"\b{re.escape(b)}\b", sentence, re.I)
                ),
                None,
            )
            if brand is None:
                continue
            rows = by_brand[brand]
            categories = {
                str(row.get("category") or "")
                for row in rows
                if row.get("category")
                and re.search(
                    r"\b"
                    + r"[\s_-]".join(map(re.escape, str(row["category"]).split("_")))
                    + r"\b",
                    sentence,
                    re.I,
                )
            }
            ids = [
                str(row["product_id"]).strip()
                for row in rows
                if not categories or str(row.get("category") or "") in categories
            ]
            return "|".join(dict.fromkeys(sorted(ids))), sentence.strip(" -")
    return None


def agreements_from_documents(
    docs: list[dict[str, str]],
    stores: list[dict[str, Any]],
    date_order: str = DEFAULT_DATE_ORDER,
) -> list[AgreementView]:
    """Same merge as `load_agreements`, from documents the store already read."""

    return read_agreements(docs, stores, date_order).views


_TRACKED = (
    "start_date",
    "end_date",
    "monthly_fee_inr",
    "stores",
    "cluster",
    "compliance_threshold_pct",
    "shelf_share_pct",
    "mechanic",
    "promo_code",
    "products",
)


def read_agreements(
    docs: list[dict[str, str]],
    stores: list[dict[str, Any]],
    date_order: str = DEFAULT_DATE_ORDER,
    extract: Extractor | None = None,
    products: Sequence[Mapping[str, Any]] | None = None,
) -> AgreementRead:
    """Base agreements merged with their amendments, in amendment-number order.

    `extract` (optional, a model) is asked only about an agreement the rules
    left without a term the checks need, and only for those terms. `products`
    (products.csv rows, optional) turns a range named in words ("Ravenfield
    beverages") into product ids; the products never decide a finding.
    """

    bases: dict[str, tuple[dict[str, str], dict[str, str]]] = {}
    amendments: dict[str, list[tuple[int, dict[str, str], dict[str, str]]]] = {}
    texts: dict[str, list[str]] = {}
    for doc in docs:
        stem = doc["id"]
        data, quotes = parse_terms(doc["text"], date_order)
        texts.setdefault(stem.upper().split("_AMEND_")[0], []).append(doc["text"])
        amend = AMENDMENT_FILE.fullmatch(stem)
        if amend:
            agreement_id = amend.group(1).upper()
            amendments.setdefault(agreement_id, []).append(
                (int(amend.group(2)), data, quotes)
            )
            continue
        if AGREEMENT_FILE.fullmatch(stem):
            agreement_id = stem.upper()
            data["agreement_id"] = agreement_id
            bases[agreement_id] = (data, quotes)

    stores_by_cluster: dict[str, list[str]] = {}
    retailer_of: dict[str, str] = {
        str(row.get("store_id") or "").strip(): str(
            row.get("retailer_id") or ""
        ).strip()
        for row in stores
    }
    for row in stores:
        cluster = str(row.get("cluster") or "").strip()
        store_id = str(row.get("store_id") or "").strip()
        if cluster and store_id:
            stores_by_cluster.setdefault(cluster, []).append(store_id)

    read = AgreementRead()
    for agreement_id in sorted(bases):
        data, quotes = dict(bases[agreement_id][0]), dict(bases[agreement_id][1])
        file_for = {key: agreement_id for key in _TRACKED}
        for number, amend_data, amend_quotes in sorted(
            amendments.get(agreement_id, []), key=lambda item: item[0]
        ):
            file_id = f"{agreement_id}_amend_{number}"
            for key, value in amend_data.items():
                if key in ("agreement_id", "amendment", "signed_date", "bad_dates"):
                    continue
                # A new store list replaces a cluster, and the other way round.
                if key == "stores":
                    data.pop("cluster", None)
                if key == "cluster":
                    data.pop("stores", None)
                data[key] = value
                quotes[key] = amend_quotes.get(key, f"{key}: {value}")
                file_for[key] = file_id
        if data.get("cluster") and not data.get("stores"):
            data["stores"] = "|".join(
                sorted(stores_by_cluster.get(data["cluster"], []))
            )
            file_for["stores"] = file_for.get("cluster", agreement_id)
        if not data.get("products") and products:
            named = range_products(texts.get(agreement_id, []), products)
            if named and named[0]:
                data["products"], quotes["products"] = named
        if not data.get("retailer_id"):
            # Named, not numbered ("Dunewick Daily will run..."): the stores say whose it is.
            owners = {
                retailer_of.get(store, "")
                for store in _stores_from(data.get("stores", ""))
            } - {""}
            if len(owners) == 1:
                data["retailer_id"] = owners.pop()
                quotes["retailer_id"] = quotes.get("stores", "")
                file_for["retailer_id"] = file_for.get("stores", agreement_id)
        start = _parse_date(data.get("start_date", ""))
        end = _parse_date(data.get("end_date", ""))
        fee = _parse_int(data.get("monthly_fee_inr", ""))
        threshold = _parse_int(data.get("compliance_threshold_pct", ""))
        mechanic = (data.get("mechanic") or "").strip()
        shelf = _parse_int(data.get("shelf_share_pct", ""))
        missing = [key for key in NEEDED_TO_CHECK if not data.get(key)]
        if "shelf_placement" in mechanic.split("+") and shelf is None:
            missing.append("shelf_share_pct")
        if missing and extract is not None:
            located = extract(
                agreement_id, "\n\n".join(texts.get(agreement_id, [])), missing
            )
            for key, (value, quote) in located.items():
                data[key] = value
                quotes[key] = quote
                file_for[key] = agreement_id
            if located:
                read.model_read[agreement_id] = sorted(located)
            if data.get("cluster") and not data.get("stores"):
                data["stores"] = "|".join(
                    sorted(stores_by_cluster.get(data["cluster"], []))
                )
            start = _parse_date(data.get("start_date", ""))
            end = _parse_date(data.get("end_date", ""))
            fee = _parse_int(data.get("monthly_fee_inr", ""))
            threshold = _parse_int(data.get("compliance_threshold_pct", ""))
            mechanic = (data.get("mechanic") or "").strip()
            shelf = _parse_int(data.get("shelf_share_pct", ""))
            missing = [key for key in NEEDED_TO_CHECK if not data.get(key)]
            if "shelf_placement" in mechanic.split("+") and shelf is None:
                missing.append("shelf_share_pct")
        if missing or start is None or end is None or fee is None or threshold is None:
            read.incomplete[agreement_id] = Incomplete(
                agreement_id,
                tuple(missing) or ("start_date",),
                (data.get("retailer_id") or "").strip(),
                (data.get("promo_code") or "").strip(),
            )
            continue
        read.views.append(
            AgreementView(
                agreement_id=agreement_id,
                retailer_id=(data.get("retailer_id") or "").strip(),
                promo_code=(data.get("promo_code") or "").strip(),
                mechanic=mechanic,
                start=start,
                end=end,
                fee=fee,
                threshold_pct=threshold,
                shelf_share=shelf,
                stores=frozenset(_stores_from(data.get("stores", ""))),
                products=tuple(_stores_from(data.get("products", ""))),
                cluster=(data.get("cluster") or "").strip() or None,
                file_for=file_for,
                quotes=quotes,
            )
        )
    return read


def view_to_row(view: AgreementView) -> dict[str, Any]:
    """One row of clean.agreements: the terms, plus the evidence lines and deciding files."""

    return {
        "agreement_id": view.agreement_id,
        "retailer_id": view.retailer_id,
        "promo_code": view.promo_code,
        "mechanic": view.mechanic,
        "start_date": view.start.isoformat(),
        "end_date": view.end.isoformat(),
        "monthly_fee_inr": view.fee,
        "threshold_pct": view.threshold_pct,
        "shelf_share_pct": "" if view.shelf_share is None else str(view.shelf_share),
        "stores": "|".join(sorted(view.stores)),
        "products": "|".join(view.products),
        "cluster": view.cluster or "",
        "file_for": json.dumps(view.file_for, sort_keys=True),
        "quotes": json.dumps(view.quotes, sort_keys=True, ensure_ascii=False),
    }


def view_from_row(row: Mapping[str, Any]) -> AgreementView:
    shelf = str(row.get("shelf_share_pct") or "").strip()
    return AgreementView(
        agreement_id=str(row["agreement_id"]),
        retailer_id=str(row.get("retailer_id") or ""),
        promo_code=str(row.get("promo_code") or ""),
        mechanic=str(row.get("mechanic") or ""),
        start=date.fromisoformat(str(row["start_date"])[:10]),
        end=date.fromisoformat(str(row["end_date"])[:10]),
        fee=int(row["monthly_fee_inr"]),
        threshold_pct=int(row["threshold_pct"]),
        shelf_share=int(float(shelf)) if shelf else None,
        stores=frozenset(_stores_from(str(row.get("stores") or ""))),
        products=tuple(_stores_from(str(row.get("products") or ""))),
        cluster=str(row.get("cluster") or "") or None,
        file_for=json.loads(str(row.get("file_for") or "{}")),
        quotes=json.loads(str(row.get("quotes") or "{}")),
    )


def agreements_in_store(
    store: Any, date_order: str = DEFAULT_DATE_ORDER
) -> AgreementRead:
    """The agreements read_agreements wrote (one source for every later step).

    A store without clean.agreements (a block run on its own) reads the documents.
    """

    tables = set(store.tables())
    if "clean.agreements" not in tables:
        stores = store.query("SELECT store_id, retailer_id, cluster FROM raw.stores")
        products = (
            store.query("SELECT * FROM raw.products")
            if "raw.products" in tables
            else []
        )
        return read_agreements(
            store.documents("agreements"), stores, date_order, products=products
        )
    read = AgreementRead(
        views=[
            view_from_row(row) for row in store.query("SELECT * FROM clean.agreements")
        ]
    )
    if "clean.incomplete_agreements" in tables:
        for row in store.query("SELECT * FROM clean.incomplete_agreements"):
            read.incomplete[str(row["agreement_id"])] = Incomplete(
                str(row["agreement_id"]),
                tuple(_stores_from(str(row.get("missing") or ""))),
                str(row.get("retailer_id") or ""),
                str(row.get("promo_code") or ""),
            )
    return read
