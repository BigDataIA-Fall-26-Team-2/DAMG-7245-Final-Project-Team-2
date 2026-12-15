"""Model client for the agent's model calls: claim fallback (#16) and Ask the Data (#15) (README 5.5, 5.6, §10).

AnthropicModel calls Claude through the official Anthropic SDK. The SDK is imported only when an
AnthropicModel is created, and the API key is read only from the ANTHROPIC_API_KEY environment
variable; it is never written anywhere. FakeModel replays scripted replies, so tests and CI make no
real calls and need no key.

The caller passes the Pydantic model the answer must follow (`output_format`); the model returns
only that, and code checks it again before using it. Each claim or question has a Budget; every
call is written to a CallLog with model, tokens, cost, latency and outcome, but never the prompt or
the user's text.

This file is shared by #16 and #15: edit it only on the #16 branch and copy it unchanged to #15.
"""
import json
import logging
import os
import time
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Callable, Literal, Protocol

from pydantic import BaseModel, ValidationError

MODEL_ID = "claude-haiku-5-5"
MIN_MAX_TOKENS = 500                      # never ask for fewer output tokens than this
LOG_PATH = Path("logs/model_calls.jsonl")   # gitignored

# USD per 1M tokens (input, output), for prompts up to 100K tokens. Source: the Claude API
# reference bundled with Claude Code, cached 2026-11-03. Check against Anthropic's pricing page
# before reporting costs. A model not listed here is logged with cost None (unknown).
PRICES = {"claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50"))}


@dataclass(frozen=True)
class Budget:
    """Limits per claim or question, across all calls, retries and repairs (README 5.6 "Cost and time").
    The defaults are the per-claim caps; Ask the Data uses max_input_tokens=10_000."""
    max_calls: int = 3
    max_input_tokens: int = 8000
    max_output_tokens: int = 1000
    seconds: float = 30.0
    max_tool_calls: int = 4            # read-only tool calls the model may ask for (README 5.5)


@dataclass
class Reply:
    parsed: BaseModel | None           # the output_format instance; None if missing or not valid JSON
    input_tokens: int | None           # None when the provider's usage was not available
    output_tokens: int | None
    stop_reason: str | None


class ModelError(Exception):
    """A failed call. `kind` is a short label for the log (never the provider's message text)."""
    def __init__(self, kind: str, retryable: bool):
        super().__init__(kind)
        self.kind, self.retryable = kind, retryable


class ModelUnavailable(Exception):
    """No model can be used (no API key). The caller falls back to its no-model answer."""


class ModelClient(Protocol):
    model: str
    def count_tokens(self, system: str, messages: list[dict], output_format: type[BaseModel]) -> int: ...
    def extract(self, system: str, messages: list[dict], output_format: type[BaseModel],
                max_tokens: int, timeout: float) -> Reply: ...


def cost_usd(model: str, input_tokens: int | None, output_tokens: int | None) -> Decimal | None:
    if model not in PRICES or input_tokens is None or output_tokens is None:
        return None
    price_in, price_out = PRICES[model]
    return (price_in * input_tokens + price_out * output_tokens) / 1_000_000


@dataclass
class CallRecord:
    """One log line. No prompt text and no user text: the sentence or question is identified by its hash."""
    timestamp: str
    task: str                          # claim_fallback | ask_the_data
    event: Literal["call", "stop"]     # "stop": the task ended without a further call
    model: str
    prompt_version: str
    input_sha256: str                  # SHA-256 of the memo sentence or question
    context: dict[str, str]            # non-private identifiers, e.g. memo trust ID and month
    attempt: int                       # 1-based call number for this claim or question; 0 for a stop
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: str | None
    latency_ms: int | None
    outcome: str                       # ok | invalid | truncated | refusal | error:<kind> | <stop reason>
    retry: bool                        # this call repeats one that failed with a temporary error
    repair: bool                       # this call asks again after an invalid or blocked answer
    fallback_reason: str | None        # why the model was used, e.g. rules_unmapped; None if always used
    tools: list[str] = field(default_factory=list)   # tool names this call asked for (no arguments)


@dataclass
class CallLog:
    """Records kept in memory; also appended to a JSONL file when a path is given."""
    path: Path | None = None
    records: list[CallRecord] = field(default_factory=list)

    def add(self, record: CallRecord) -> None:
        self.records.append(record)
        if self.path:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a") as f:
                    f.write(json.dumps(asdict(record)) + "\n")
            except OSError:
                # Preserve the paid result and emit the same sanitized usage record at ERROR.
                logging.getLogger(__name__).error("Model usage file unavailable; fallback record: %s",
                                                 json.dumps(asdict(record)))


class AnthropicModel:
    """Claude through the official SDK. Thinking is off, so thinking tokens cannot use up the
    1,000-token output cap; no temperature or other sampling setting is sent (Haiku 5.5 rejects
    non-default values). The SDK's own retries are off: the caller retries within its budget."""

    def __init__(self, model: str = MODEL_ID):
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise ModelUnavailable("ANTHROPIC_API_KEY is not set")
        try:
            import anthropic             # imported only when a real model is used
        except ImportError as exc:
            raise ModelUnavailable("Anthropic SDK is not installed; install the API requirements") from exc
        self._sdk = anthropic
        self._client = anthropic.Anthropic(api_key=key, max_retries=0, timeout=30.0)
        self.model = model

    def _error(self, e: Exception) -> ModelError:
        sdk = self._sdk
        if isinstance(e, sdk.APITimeoutError):
            return ModelError("timeout", True)
        if isinstance(e, sdk.APIConnectionError):
            return ModelError("connection", True)
        if isinstance(e, sdk.APIStatusError):
            return ModelError(f"http_{e.status_code}", e.status_code == 429 or e.status_code >= 500)
        return ModelError(type(e).__name__, False)

    def count_tokens(self, system: str, messages: list[dict], output_format: type[BaseModel]) -> int:
        try:
            return self._client.messages.count_tokens(
                model=self.model, system=system, messages=messages,
                output_format=output_format, thinking={"type": "disabled"}).input_tokens
        except self._sdk.APIError as e:
            raise self._error(e) from None

    def extract(self, system: str, messages: list[dict], output_format: type[BaseModel],
                max_tokens: int, timeout: float) -> Reply:
        try:
            r = self._client.messages.parse(
                model=self.model, max_tokens=max_tokens, system=system, messages=messages,
                output_format=output_format, thinking={"type": "disabled"}, timeout=timeout)
        except ValidationError:
            # parse() validates the JSON after the call; on failure the usage is not returned,
            # so the caller charges the budget conservatively.
            return Reply(parsed=None, input_tokens=None, output_tokens=None, stop_reason=None)
        except self._sdk.APIError as e:
            raise self._error(e) from None
        return Reply(parsed=r.parsed_output, input_tokens=r.usage.input_tokens,
                     output_tokens=r.usage.output_tokens, stop_reason=r.stop_reason)


class FakeClock:
    """A clock tests can move forward, so time limits are tested without sleeping."""
    def __init__(self, start: float = 0.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeModel:
    """Replays scripted replies in order: each item is a Reply or an exception to raise.
    Records what it was asked, so tests can check max_tokens, timeouts and messages."""
    model = "fake"

    def __init__(self, replies: list, input_tokens: int = 1000, clock: FakeClock | None = None,
                 seconds_per_call: float = 0.0):
        self.replies = list(replies)
        self.input_tokens = input_tokens
        self.clock, self.seconds_per_call = clock, seconds_per_call
        self.calls: list[dict] = []

    @staticmethod
    def reply(parsed: BaseModel | None, input_tokens: int = 1000, output_tokens: int = 100,
              stop_reason: str = "end_turn") -> Reply:
        return Reply(parsed=parsed, input_tokens=input_tokens, output_tokens=output_tokens,
                     stop_reason=stop_reason)

    def count_tokens(self, system: str, messages: list[dict], output_format: type[BaseModel]) -> int:
        return self.input_tokens

    def extract(self, system: str, messages: list[dict], output_format: type[BaseModel],
                max_tokens: int, timeout: float) -> Reply:
        self.calls.append({"system": system, "messages": messages, "output_format": output_format,
                           "max_tokens": max_tokens, "timeout": timeout})
        if self.clock:
            self.clock.advance(self.seconds_per_call)
        if not self.replies:
            raise AssertionError("FakeModel ran out of scripted replies")
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


Clock = Callable[[], float]
DEFAULT_CLOCK: Clock = time.monotonic
