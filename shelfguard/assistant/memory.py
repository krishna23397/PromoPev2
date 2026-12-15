"""Memory, cache and metrics for the chat, in one sqlite file.

turns      every question and answer, per session (the conversation memory)
summaries  older turns folded into one line, so the prompt stays small
entities   the last retailer / store / deal / rep a session talked about, so
           "and for R03?" or "what about that store?" resolves
cache      answers keyed by mode, question, data version, rules version,
           tool-registry version and prompt version; any change misses
metrics    one row per answer: latency, model calls, tokens, cost, tools,
           cache hit, planner, guard events (the AI metrics dashboard)
spans      one row per step of an answer (observability / tracing)
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

_LOCK = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS turns (id INTEGER PRIMARY KEY, session TEXT, mode TEXT,
  question TEXT, answer TEXT, tools TEXT, at REAL);
CREATE TABLE IF NOT EXISTS summaries (session TEXT PRIMARY KEY, text TEXT, upto INTEGER);
CREATE TABLE IF NOT EXISTS entities (session TEXT, kind TEXT, value TEXT, at REAL,
  PRIMARY KEY (session, kind));
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, payload TEXT, at REAL, hits INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS metrics (id INTEGER PRIMARY KEY, at REAL, session TEXT, mode TEXT,
  planner TEXT, tools TEXT, latency_ms REAL, model_calls INTEGER, input_tokens INTEGER,
  output_tokens INTEGER, cost_usd REAL, cache_hit INTEGER, refused INTEGER, grounded INTEGER,
  guard_events INTEGER, versions TEXT);
CREATE TABLE IF NOT EXISTS spans (id INTEGER PRIMARY KEY, trace TEXT, name TEXT, ms REAL, detail TEXT, at REAL);
"""


class Memory:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(SCHEMA)

    def _db(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    # ---- conversation ----

    def history(self, session: str, turns: int) -> tuple[str, list[dict[str, str]]]:
        """(summary of older turns, the last `turns` turns oldest first)."""

        with _LOCK, self._db() as db:
            rows = db.execute(
                "SELECT id, question, answer FROM turns WHERE session = ? ORDER BY id DESC LIMIT ?",
                (session, turns),
            ).fetchall()
            summary = db.execute(
                "SELECT text FROM summaries WHERE session = ?", (session,)
            ).fetchone()
        recent = [
            {"question": row["question"], "answer": row["answer"][:400]}
            for row in reversed(rows)
        ]
        return (summary["text"] if summary else ""), recent

    def remember(
        self,
        session: str,
        mode: str,
        question: str,
        answer: str,
        tools: list[str],
        keep: int,
    ) -> None:
        with _LOCK, self._db() as db:
            db.execute(
                "INSERT INTO turns (session, mode, question, answer, tools, at) VALUES (?, ?, ?, ?, ?, ?)",
                (session, mode, question, answer[:2000], ",".join(tools), time.time()),
            )
            # Fold turns older than the window into the summary: question -> tool.
            old = db.execute(
                "SELECT id, question, tools FROM turns WHERE session = ? ORDER BY id DESC LIMIT -1 OFFSET ?",
                (session, keep),
            ).fetchall()
            if old:
                previous = db.execute(
                    "SELECT text, upto FROM summaries WHERE session = ?", (session,)
                ).fetchone()
                upto = previous["upto"] if previous else 0
                fresh = [row for row in reversed(old) if row["id"] > upto]
                if fresh:
                    parts = [previous["text"]] if previous else []
                    parts += [
                        f"asked '{row['question'][:60]}' ({row['tools']})"
                        for row in fresh
                    ]
                    text = "; ".join(parts)[-1200:]
                    db.execute(
                        "INSERT OR REPLACE INTO summaries (session, text, upto) VALUES (?, ?, ?)",
                        (session, text, max(row["id"] for row in fresh)),
                    )

    def entities(self, session: str) -> dict[str, str]:
        with _LOCK, self._db() as db:
            rows = db.execute(
                "SELECT kind, value FROM entities WHERE session = ?", (session,)
            ).fetchall()
        return {row["kind"]: row["value"] for row in rows}

    def set_entities(self, session: str, found: dict[str, str]) -> None:
        if not found:
            return
        with _LOCK, self._db() as db:
            for kind, value in found.items():
                db.execute(
                    "INSERT OR REPLACE INTO entities (session, kind, value, at) VALUES (?, ?, ?, ?)",
                    (session, kind, value, time.time()),
                )

    # ---- cache ----

    def cache_get(self, key: str, ttl_s: float = 24 * 3600) -> dict[str, Any] | None:
        with _LOCK, self._db() as db:
            row = db.execute(
                "SELECT payload, at FROM cache WHERE key = ?", (key,)
            ).fetchone()
            if row is None or time.time() - row["at"] > ttl_s:
                return None
            db.execute("UPDATE cache SET hits = hits + 1 WHERE key = ?", (key,))
        return json.loads(row["payload"])

    def cache_put(self, key: str, payload: dict[str, Any]) -> None:
        with _LOCK, self._db() as db:
            db.execute(
                "INSERT OR REPLACE INTO cache (key, payload, at, hits) VALUES (?, ?, ?, 0)",
                (key, json.dumps(payload, default=str), time.time()),
            )

    # ---- metrics and traces ----

    def record(self, session: str, mode: str, result: dict[str, Any]) -> None:
        metrics = result["metrics"]
        with _LOCK, self._db() as db:
            db.execute(
                "INSERT INTO metrics (at, session, mode, planner, tools, latency_ms, model_calls, input_tokens,"
                " output_tokens, cost_usd, cache_hit, refused, grounded, guard_events, versions)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    time.time(),
                    session,
                    mode,
                    metrics["planner"],
                    ",".join(call["tool"] for call in result.get("tools", [])),
                    metrics["latency_ms"],
                    metrics["model_calls"],
                    metrics["input_tokens"],
                    metrics["output_tokens"],
                    metrics["cost_usd"],
                    int(metrics["cache_hit"]),
                    int(result.get("refused", False)),
                    int(metrics.get("grounded", True)),
                    len(result.get("guard", [])),
                    json.dumps(result.get("versions", {})),
                ),
            )
            for span in result.get("trace", []):
                db.execute(
                    "INSERT INTO spans (trace, name, ms, detail, at) VALUES (?, ?, ?, ?, ?)",
                    (
                        result["trace_id"],
                        span["name"],
                        span["ms"],
                        span.get("detail", ""),
                        time.time(),
                    ),
                )

    def spent_since(self, since: float) -> float:
        """Model dollars spent on answers since a time (seconds since the epoch)."""
        with _LOCK, self._db() as db:
            row = db.execute(
                "SELECT coalesce(sum(cost_usd), 0) FROM metrics WHERE at >= ?", (since,)
            ).fetchone()
        return float(row[0] or 0.0)

    def session_usage(self, session: str) -> dict[str, Any]:
        """What one chat has used: questions that count against its limit (a ready-made
        FAQ answer and a refusal at the limit do not), model calls, tokens and cost."""
        with _LOCK, self._db() as db:
            row = db.execute(
                "SELECT"
                " coalesce(sum(CASE WHEN planner NOT IN ('faq', 'limit') THEN 1 ELSE 0 END), 0),"
                " count(*),"
                " coalesce(sum(model_calls), 0), coalesce(sum(input_tokens), 0),"
                " coalesce(sum(output_tokens), 0), coalesce(sum(cost_usd), 0),"
                " coalesce(sum(cache_hit), 0),"
                " coalesce(sum(CASE WHEN model_calls = 0 AND planner != 'limit' THEN 1 ELSE 0 END), 0)"
                " FROM metrics WHERE session = ?",
                (session,),
            ).fetchone()
        return {
            "asked": int(row[0]),
            "answers": int(row[1]),
            "model_calls": int(row[2]),
            "input_tokens": int(row[3]),
            "output_tokens": int(row[4]),
            "cost_usd": round(float(row[5]), 6),
            "cache_hits": int(row[6]),
            "free_answers": int(row[7]),
        }

    def dashboard(self, last: int = 500) -> dict[str, Any]:
        with _LOCK, self._db() as db:
            rows = [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM metrics ORDER BY id DESC LIMIT ?", (last,)
                ).fetchall()
            ]
            cache_rows = db.execute(
                "SELECT count(*) AS n, coalesce(sum(hits), 0) AS hits FROM cache"
            ).fetchone()
        if not rows:
            return {"questions": 0, "recent": []}
        latencies = sorted(row["latency_ms"] for row in rows)

        def pct(p: float) -> float:
            return round(latencies[min(len(latencies) - 1, int(p * len(latencies)))], 1)

        tools: dict[str, int] = {}
        for row in rows:
            for name in filter(None, (row["tools"] or "").split(",")):
                tools[name] = tools.get(name, 0) + 1
        by_mode: dict[str, int] = {}
        planners: dict[str, int] = {}
        for row in rows:
            by_mode[row["mode"]] = by_mode.get(row["mode"], 0) + 1
            planners[row["planner"]] = planners.get(row["planner"], 0) + 1
        return {
            "questions": len(rows),
            "by_mode": by_mode,
            "planners": planners,
            "latency_ms": {"p50": pct(0.5), "p95": pct(0.95), "max": latencies[-1]},
            "model_calls": sum(row["model_calls"] for row in rows),
            "input_tokens": sum(row["input_tokens"] for row in rows),
            "output_tokens": sum(row["output_tokens"] for row in rows),
            "cost_usd": round(sum(row["cost_usd"] for row in rows), 6),
            "cache_hit_rate": round(
                sum(row["cache_hit"] for row in rows) / len(rows), 3
            ),
            "cached_answers": cache_rows["n"],
            "refused": sum(row["refused"] for row in rows),
            "ungrounded": sum(1 for row in rows if not row["grounded"]),
            "guard_events": sum(row["guard_events"] for row in rows),
            "tools": dict(sorted(tools.items(), key=lambda item: -item[1])),
            "recent": [
                {
                    key: row[key]
                    for key in (
                        "mode",
                        "planner",
                        "tools",
                        "latency_ms",
                        "model_calls",
                        "cost_usd",
                        "cache_hit",
                    )
                }
                for row in rows[:15]
            ],
        }

    def trace(self, trace_id: str) -> list[dict[str, Any]]:
        with _LOCK, self._db() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT name, ms, detail FROM spans WHERE trace = ? ORDER BY id",
                    (trace_id,),
                ).fetchall()
            ]
