"""Clumsy mode: make deduction references and rep notes harder to read, on top of a data folder.

Real references and notes are typed in a hurry, scanned, or written in a mix of
languages. This takes a finished data folder (data/out by default), copies it, and
rewrites two text columns only:

  deductions.csv  reference_text   deal codes garbled the way people and scanners do
  visits.csv      rep_notes        abbreviations, typos, Hinglish, filler

Every rewrite keeps the meaning: the same deal is named, the same thing is said
about the shelf. So the answer key copied with the folder still holds, and a
method that reads like a person (fuzzy, or a model) can still get it right while
literal and normalized matching miss. Nothing else changes: ids, amounts, dates,
checkboxes, agreements and sales are copied as they are. Raw source files are not
touched unless asked (--raw).

What changed is listed in <out>/_key/clumsy_changes.json (with the generator's
other records; the system never reads _key/), so research can show, line by line,
which garble each method survived.

  python data/clumsy.py --src data/out --out data/clumsy
  python data/clumsy.py --src data/out --out data/clumsy --deductions 0.5 --notes 0.5 --seed 7

Settings default from data/generator.yaml (clumsy:).
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import shutil
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent

# Deal codes as the generators write them: an agreement id (A004, A0004), a promo
# code (PC-1234, NV-R001-25-0966). Separators inside may be a space, a hyphen or none.
_ID = re.compile(r"(?<![A-Za-z0-9])A[\s-]?(\d{3,4})(?!\d)", re.IGNORECASE)
_PROMO = re.compile(
    r"(?<![A-Za-z0-9])(?:PC[\s-]?(?P<pc>\d{4})"
    r"|(?P<brand>[A-Za-z]{2})[\s-]?R[\s-]?(?P<r>\d{2,4})[\s-]?(?P<y>\d{2})[\s-]?(?P<n>\d{4}))(?!\d)",
    re.IGNORECASE,
)

# Digits written as letters that look like them, as a scan or a hurried hand does
_LOOKALIKE = {"0": ["O", "o"], "1": ["l", "I"], "5": ["S"], "8": ["B"], "2": ["Z"]}
_WORDS = [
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

ID_STYLES = ("ocr", "agreement_number", "spelled_number", "spaced")
PROMO_STYLES = ("ocr", "serial_only", "scrambled", "spaced")

# Notes: shorter or local ways to say the same words. Only words that do not flip
# the meaning are swapped; a negation stays a negation ("not" -> "nt" or "nahi").
_NOTE_SWAPS = {
    "display": ["dsply", "disp", "displey"],
    "not": ["nt", "nahi", "na"],
    "available": ["avlbl", "avail"],
    "stock": ["stk", "stok"],
    "shelf": ["shlf", "shelve"],
    "price": ["prce", "rate"],
    "promotion": ["promo", "promtion"],
    "customers": ["custmrs", "log"],
    "manager": ["mgr", "manajer"],
    "setup": ["set up", "setp"],
    "today": ["2day", "aaj"],
    "fine": ["fyn", "theek"],
    "there": ["thr", "wahan"],
    "missing": ["mising", "gayab"],
    "regular": ["reg", "regulr"],
    "store": ["stor", "dukaan"],
    "offer": ["ofer", "offr"],
    "and": ["n", "&"],
    "the": ["d", "da"],
    "is": ["s", "hai"],
}
_NOTE_WRAP = [
    "sir, {}",
    "{} ji",
    "{} pls note",
    "{} only",
    "fyi {}",
    "{} .. will chk again",
]
_REF_FILLER = [
    "pls chk",
    "as discussed",
    "ka claim",
    "wala deduction",
    "ref",
    "kindly adjust",
]


def _settings(path: Path) -> dict[str, Any]:
    defaults = {"deductions": 0.4, "notes": 0.4, "seed": 7}
    if path.exists():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        defaults.update(loaded.get("clumsy") or {})
    return defaults


def _lookalike(digits: str, rng: random.Random) -> str:
    """At least one digit written as a letter that looks like it."""

    chars = list(digits)
    spots = [i for i, ch in enumerate(chars) if ch in _LOOKALIKE]
    if not spots:
        return digits
    for index in rng.sample(spots, k=min(len(spots), rng.choice([1, 1, 2]))):
        chars[index] = rng.choice(_LOOKALIKE[chars[index]])
    return "".join(chars)


def garble_id(digits: str, rng: random.Random) -> tuple[str, str]:
    """An agreement id (its digits) written another way, and the style used."""

    number = int(digits)
    styles = list(ID_STYLES)
    if number >= len(_WORDS):
        styles.remove("spelled_number")
    if not any(ch in _LOOKALIKE for ch in digits):
        styles.remove("ocr")
    style = rng.choice(styles)
    if style == "ocr":
        return f"A{_lookalike(digits, rng)}", style
    if style == "agreement_number":
        word = rng.choice(
            ["agrmt no.", "agreement no", "deal #", "contract no.", "agmt #"]
        )
        return f"{word} {number}", style
    if style == "spelled_number":
        return f"{rng.choice(['agreement', 'deal', 'agrmt'])} {_WORDS[number]}", style
    return "A " + " ".join(digits), style


def garble_promo(match: re.Match[str], rng: random.Random) -> tuple[str, str]:
    """A promo code written another way, and the style used."""

    if match.group("pc"):
        prefix, serial = "PC", match.group("pc")
        parts = [prefix, serial]
    else:
        prefix = (
            f"{match.group('brand').upper()}-R{match.group('r')}-{match.group('y')}"
        )
        serial = match.group("n")
        parts = [
            match.group("brand").upper(),
            f"R{match.group('r')}",
            match.group("y"),
            serial,
        ]
    style = rng.choice(PROMO_STYLES)
    if style == "ocr" and any(ch in _LOOKALIKE for ch in serial):
        return f"{prefix}-{_lookalike(serial, rng)}", style
    if style == "serial_only":
        return f"promo {rng.choice(['ending', 'ending in', 'serial'])} {serial}", style
    if style == "scrambled" and len(parts) > 2:
        return f"{serial} / {' '.join(parts[:-1])}", style
    return " ".join(
        " ".join(part) if part.isdigit() else part for part in parts
    ), "spaced"


def clumsy_reference(text: str, rng: random.Random) -> tuple[str, list[str]]:
    """The reference with each deal code garbled, and the styles used."""

    styles: list[str] = []

    def promo(match: re.Match[str]) -> str:
        written, style = garble_promo(match, rng)
        styles.append(f"promo:{style}")
        return written

    def agreement(match: re.Match[str]) -> str:
        written, style = garble_id(match.group(1), rng)
        styles.append(f"id:{style}")
        return written

    out = _PROMO.sub(promo, text)
    out = _ID.sub(agreement, out)
    if styles and rng.random() < 0.5:
        out = f"{out} {rng.choice(_REF_FILLER)}"
    return out, styles


def _typo(word: str, rng: random.Random) -> str:
    if len(word) < 5 or not word.isalpha():
        return word
    i = rng.randrange(1, len(word) - 2)
    return word[:i] + word[i + 1] + word[i] + word[i + 2 :]


def clumsy_note(note: str, rng: random.Random) -> str:
    """The same note, written the way a hurried rep types it."""

    words = re.findall(r"\S+", note)
    out = []
    for word in words:
        bare = re.sub(r"[^\w]", "", word).lower()
        tail = word[len(word.rstrip(".,!?")) :]
        if bare in _NOTE_SWAPS and rng.random() < 0.6:
            out.append(rng.choice(_NOTE_SWAPS[bare]) + tail)
        elif rng.random() < 0.12:
            out.append(_typo(word, rng))
        else:
            out.append(word)
    text = " ".join(out)
    if rng.random() < 0.35:
        text = rng.choice(_NOTE_WRAP).format(text)
    if rng.random() < 0.3:
        text = text.lower()
    return text


def _read(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def _write(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def make_clumsy(
    src: Path,
    out: Path,
    *,
    deductions: float = 0.4,
    notes: float = 0.4,
    seed: int = 7,
    raw: bool = False,
) -> dict[str, Any]:
    """Copy src to out and garble a share of references and notes. Returns a summary."""

    if not (src / "deductions.csv").exists():
        raise FileNotFoundError(f"{src} has no deductions.csv")
    if out.resolve() == src.resolve():
        raise ValueError("--out must be a new folder, not the source")
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(src, out)
    rng = random.Random(seed)
    changes: list[dict[str, Any]] = []

    fields, rows = _read(out / "deductions.csv")
    styles_used: dict[str, int] = {}
    for row in rows:
        text = row.get("reference_text") or ""
        has_code = bool(_ID.search(text) or _PROMO.search(text))
        if not has_code or rng.random() >= deductions:
            continue
        new, styles = clumsy_reference(text, rng)
        if new != text:
            row["reference_text"] = new
            for style in styles:
                styles_used[style] = styles_used.get(style, 0) + 1
            changes.append(
                {
                    "file": "deductions.csv",
                    "id": row["deduction_id"],
                    "column": "reference_text",
                    "styles": styles,
                    "before": text,
                    "after": new,
                }
            )
    _write(out / "deductions.csv", fields, rows)
    references = len(changes)

    fields, rows = _read(out / "visits.csv")
    for row in rows:
        note = row.get("rep_notes") or ""
        if not note or rng.random() >= notes:
            continue
        new = clumsy_note(note, rng)
        if new != note:
            row["rep_notes"] = new
            changes.append(
                {
                    "file": "visits.csv",
                    "id": row["visit_id"],
                    "column": "rep_notes",
                    "styles": ["note"],
                    "before": note,
                    "after": new,
                }
            )
    _write(out / "visits.csv", fields, rows)

    summary = {
        "source": src.as_posix(),
        "seed": seed,
        "share": {"deductions": deductions, "notes": notes},
        "references_garbled": references,
        "notes_rewritten": len(changes) - references,
        "reference_styles": dict(sorted(styles_used.items())),
        "raw_touched": raw,
    }
    key = out / "_key"
    key.mkdir(exist_ok=True)
    (key / "clumsy_changes.json").write_text(
        json.dumps(
            {"summary": summary, "changes": changes}, indent=1, ensure_ascii=False
        )
        + "\n",
        encoding="utf-8",
    )
    if raw and (out / "raw").exists():
        summary["raw_note"] = (
            "raw/ was copied unchanged: clumsy mode garbles the clean tables"
        )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--src", type=Path, default=Path("data/out"))
    parser.add_argument("--out", type=Path, default=Path("data/clumsy"))
    parser.add_argument("--config", type=Path, default=HERE / "generator.yaml")
    parser.add_argument(
        "--deductions", type=float, help="share of references with a code to garble"
    )
    parser.add_argument("--notes", type=float, help="share of rep notes to rewrite")
    parser.add_argument("--seed", type=int)
    parser.add_argument(
        "--raw", action="store_true", help="also mark raw/ (copied unchanged)"
    )
    args = parser.parse_args(argv)
    settings = _settings(args.config)
    summary = make_clumsy(
        args.src,
        args.out,
        deductions=args.deductions
        if args.deductions is not None
        else float(settings["deductions"]),
        notes=args.notes if args.notes is not None else float(settings["notes"]),
        seed=args.seed if args.seed is not None else int(settings["seed"]),
        raw=args.raw,
    )
    print(
        f"clumsy: {summary['references_garbled']} references garbled, "
        f"{summary['notes_rewritten']} notes rewritten -> {args.out.as_posix()}"
    )
    print(
        "styles: "
        + ", ".join(f"{k} {v}" for k, v in summary["reference_styles"].items())
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
