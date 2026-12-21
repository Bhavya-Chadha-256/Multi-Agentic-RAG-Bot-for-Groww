"""Where an LLM answer comes from: a recording, Claude's rehearsal answer, or live Groq.

The capstone has one day's Groq quota to go live, so:
- No live call is made unless LLM_LIVE is on, and then only within the Groq ledger.
- Every live answer is recorded under its model and a hash of its prompt, so the same prompt
  is answered again for free.
- With LLM_LIVE off, a prompt with no recording is saved as pending. Claude writes the answer
  (a rehearsal response), and the next run replays it.
- Every call, replayed or live, is logged to llm_calls.

`ProviderClient` stands in for the Groq SDK client inside GroqLLM: it offers `lookup(params)`
for replays and `chat.completions.create(**params)` for live calls.
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import os
import sqlite3
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml

from pulse.llm.schema import DailyBudgetExhausted

LIVE_ENV = "LLM_LIVE"
BUDGET_PATH = Path(__file__).resolve().parents[3] / "config" / "groq_budget.yaml"
CURRENT_STAGE: contextvars.ContextVar[str] = contextvars.ContextVar("llm_stage", default="unknown")
CURRENT_ACTIVITY: contextvars.ContextVar[str] = contextvars.ContextVar("llm_activity", default="unnamed")


def live_enabled() -> bool:
    return os.environ.get(LIVE_ENV, "").strip().lower() in {"1", "true", "on", "yes"}


@contextmanager
def activity(name: str) -> Iterator[None]:
    """Name the ledger activity that the calls inside this block are drawn from."""
    token = CURRENT_ACTIVITY.set(name)
    try:
        yield
    finally:
        CURRENT_ACTIVITY.reset(token)


def utc_day() -> str:
    return datetime.now(UTC).date().isoformat()


def prompt_hash(params: dict[str, Any]) -> str:
    """Identify a prompt by everything that shapes the answer: model, messages and output schema."""
    key = {name: params.get(name) for name in ("model", "messages", "response_format")}
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode("utf-8")).hexdigest()


class LiveCallsOff(DailyBudgetExhausted):
    """No recording exists and LLM_LIVE is off. The prompt was saved for a rehearsal answer."""

    def __init__(self, model: str) -> None:
        Exception.__init__(self, f"LLM_LIVE is off: no live call to {model} before day 1")
        self.used, self.limit = 0, 0


class AllocationUsed(DailyBudgetExhausted):
    """The Groq ledger has no requests left for this activity and model today."""

    def __init__(self, message: str) -> None:
        Exception.__init__(self, message)
        self.used, self.limit = 0, 0


def response_object(content: str, model: str, tokens_in: int, tokens_out: int) -> SimpleNamespace:
    """A stand-in with the attributes GroqLLM reads from an SDK response."""
    message = SimpleNamespace(content=content)
    usage = SimpleNamespace(
        prompt_tokens=tokens_in, completion_tokens=tokens_out, total_tokens=tokens_in + tokens_out
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(finish_reason="stop", message=message)], usage=usage, model=model
    )


@dataclass(frozen=True)
class Budget:
    mode: str
    daily_cap: int
    evals_per_day: int
    eval_activities: frozenset[str]
    day_one: dict[str, dict[str, int]]

    @classmethod
    def load(cls, path: Path = BUDGET_PATH) -> Budget:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if data["mode"] not in ("day_one", "daily"):
            raise ValueError(f"{path.name}: mode must be day_one or daily")
        return cls(
            data["mode"],
            data["daily_cap"],
            data["evals_per_day"],
            frozenset(data["eval_activities"]),
            data["day_one"],
        )


class Ledger:
    """Counts today's live requests across both database files and refuses any over budget."""

    def __init__(
        self, budget: Budget, usage: Sequence[sqlite3.Connection], today: Callable[[], str] = utc_day
    ) -> None:
        self.budget, self.usage, self.today = budget, [*usage, *shared_usage()], today

    def used(self, model: str, activities: Sequence[str] | None = None) -> int:
        sql = "SELECT COUNT(*) FROM llm_calls WHERE day = ? AND model = ? AND source = 'live'"
        args: list[Any] = [self.today(), model]
        if activities is not None:
            sql += f" AND activity IN ({', '.join('?' for _ in activities)})"
            args += list(activities)
        return sum(_count(conn, sql, args) for conn in self.usage)

    def check(self, model: str, activity_name: str) -> None:
        if self.used(model) >= self.budget.daily_cap:
            raise AllocationUsed(f"{model}: all {self.budget.daily_cap} requests for today are used")
        if self.budget.mode == "daily":
            self._check_daily(model, activity_name)
            return
        allowed = self.budget.day_one.get(activity_name, {}).get(model, 0)
        if self.used(model, [activity_name]) >= allowed:
            raise AllocationUsed(f"{model}: the {activity_name} allocation ({allowed}) is used")

    def _check_daily(self, model: str, activity_name: str) -> None:
        if activity_name not in self.budget.eval_activities:
            return
        evals = sorted(self.budget.eval_activities)
        if self.used(model, evals) >= self.budget.evals_per_day:
            raise AllocationUsed(f"{model}: evals have used their {self.budget.evals_per_day} for today")


def shared_usage() -> list[sqlite3.Connection]:
    """The eval runner's shared record of today's live calls (LEDGER_SHARED_DB), read-only.

    Each eval row runs in a fresh app.db, so without it the ledger would see 0 calls at the start of every
    row and an allocation could be passed across rows. The runner copies each row's live calls into it.
    """
    path = os.environ.get("LEDGER_SHARED_DB")
    if not path or not Path(path).exists():
        return []
    return [sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)]


def _count(conn: sqlite3.Connection, sql: str, args: list[Any]) -> int:
    try:
        return conn.execute(sql, args).fetchone()[0]
    except sqlite3.OperationalError:  # the other program's file has no llm_calls table yet
        return 0


class ProviderClient:
    """Replaces the Groq SDK client in GroqLLM. See the module docstring."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        ledger: Ledger,
        *,
        live_client: Callable[[], Any] | None = None,
        live: Callable[[], bool] = live_enabled,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.conn = conn
        self.ledger = ledger
        self._live_client_factory = live_client or _groq_client
        self._live_client: Any = None
        self.live = live
        self.clock = clock
        self.refused = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def lookup(self, params: dict[str, Any]) -> SimpleNamespace | None:
        sources = ("live",) if self.live() else ("live", "rehearsal")
        digest = prompt_hash(params)
        for source in sources:
            row = self.conn.execute(
                "SELECT content, tokens_in, tokens_out FROM llm_recordings "
                "WHERE prompt_hash = ? AND model = ? AND source = ?",
                (digest, params["model"], source),
            ).fetchone()
            if row:
                self._log(params, digest, f"replay_{source}", "ok", row[1], row[2], 0)
                return response_object(row[0], params["model"], row[1], row[2])
        return None

    def create(self, **params: Any) -> Any:
        digest = prompt_hash(params)
        if not self.live():
            self._save_pending(params, digest)
            self._log(params, digest, "refused", "live_off", 0, 0, 0)
            self.refused += 1
            raise LiveCallsOff(params["model"])
        try:
            self.ledger.check(params["model"], CURRENT_ACTIVITY.get())
        except AllocationUsed:
            self._log(params, digest, "refused", "over_budget", 0, 0, 0)
            self.refused += 1
            raise
        return self._call_live(params, digest)

    def _call_live(self, params: dict[str, Any], digest: str) -> Any:
        if self._live_client is None:
            self._live_client = self._live_client_factory()
        started = self.clock()
        try:
            response = self._live_client.chat.completions.create(**params)
        except Exception as error:
            self._log(params, digest, "live", type(error).__name__, 0, 0, self._elapsed(started))
            raise
        usage = response.usage
        self._log(
            params, digest, "live", "ok", usage.prompt_tokens, usage.completion_tokens, self._elapsed(started)
        )
        choice = response.choices[0]
        if choice.finish_reason == "stop" and choice.message.content:
            self._record(
                params, digest, "live", choice.message.content, usage.prompt_tokens, usage.completion_tokens
            )
        return response

    def _elapsed(self, started: float) -> int:
        return round((self.clock() - started) * 1000)

    def _record(
        self, params: dict[str, Any], digest: str, source: str, content: str, tokens_in: int, tokens_out: int
    ) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO llm_recordings "
                "(prompt_hash, model, source, content, tokens_in, tokens_out, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    digest,
                    params["model"],
                    source,
                    content,
                    tokens_in,
                    tokens_out,
                    datetime.now(UTC).isoformat(timespec="seconds"),
                ),
            )

    def _save_pending(self, params: dict[str, Any], digest: str) -> None:
        request = {name: params.get(name) for name in ("model", "messages", "response_format")}
        with self.conn:
            self.conn.execute(
                "INSERT OR IGNORE INTO llm_pending (prompt_hash, model, stage, request, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    digest,
                    params["model"],
                    CURRENT_STAGE.get(),
                    json.dumps(request),
                    datetime.now(UTC).isoformat(timespec="seconds"),
                ),
            )

    def _log(
        self,
        params: dict[str, Any],
        digest: str,
        source: str,
        outcome: str,  # noqa: PLR0913
        tokens_in: int,
        tokens_out: int,
        latency_ms: int,
    ) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO llm_calls (called_at, day, activity, stage, model, prompt_hash, source, "
                "outcome, tokens_in, tokens_out, latency_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    datetime.now(UTC).isoformat(timespec="seconds"),
                    self.ledger.today(),
                    CURRENT_ACTIVITY.get(),
                    CURRENT_STAGE.get(),
                    params["model"],
                    digest,
                    source,
                    outcome,
                    tokens_in,
                    tokens_out,
                    latency_ms,
                ),
            )


def _groq_client() -> Any:
    import groq  # imported here so code that never goes live never needs the key

    key = os.environ.get("GROQ_API_KEY")
    if not key:
        raise RuntimeError("GROQ_API_KEY is not set; it is needed only when LLM_LIVE is on")
    return groq.Groq(api_key=key, max_retries=0)


def save_rehearsal_answer(conn: sqlite3.Connection, digest: str, content: str) -> str:
    """Store Claude's answer to a pending prompt. The answer must be valid JSON. Returns the model."""
    row = conn.execute("SELECT model, request FROM llm_pending WHERE prompt_hash = ?", (digest,)).fetchone()
    if row is None:
        raise KeyError(f"no pending prompt {digest[:12]}")
    json.loads(content)
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO llm_recordings "
            "(prompt_hash, model, source, content, tokens_in, tokens_out, created_at) "
            "VALUES (?, ?, 'rehearsal', ?, ?, ?, ?)",
            (
                digest,
                row[0],
                content,
                len(row[1]) // 4,
                len(content) // 4,
                datetime.now(UTC).isoformat(timespec="seconds"),
            ),
        )
        conn.execute("DELETE FROM llm_pending WHERE prompt_hash = ?", (digest,))
    return row[0]


def pending_prompts(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT prompt_hash, model, stage, request FROM llm_pending ORDER BY created_at"
    ).fetchall()
    return [
        {"prompt_hash": digest, "model": model, "stage": stage, "request": json.loads(request)}
        for digest, model, stage, request in rows
    ]


def import_answers(conn: sqlite3.Connection, lines: list[str]) -> int:
    count = 0
    for line in lines:
        if line.strip():
            answer = json.loads(line)
            save_rehearsal_answer(conn, answer["prompt_hash"], answer["content"])
            count += 1
    return count
