"""Token counts as the providers report them.

A call site opens `meter()`, runs its model call, and reads what the API said
it used. Provider code calls `report()`; it does nothing when nobody is
listening. This replaces chars/4 estimates, which missed thinking tokens and
charged cached prompt text at full price."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass
class TokenUsage:
    """`input_tokens` is the whole prompt; the cache counts are parts of it."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def reported(self) -> bool:
        return self.input_tokens > 0


_current: ContextVar[TokenUsage | None] = ContextVar("token_usage", default=None)


@contextmanager
def meter() -> Iterator[TokenUsage]:
    usage = TokenUsage()
    token = _current.set(usage)
    try:
        yield usage
    finally:
        _current.reset(token)


def report(
    input_tokens: int | None,
    output_tokens: int | None,
    *,
    cache_read: int | None = 0,
    cache_write: int | None = 0,
) -> None:
    usage = _current.get()
    if usage is None:
        return
    usage.input_tokens += int(input_tokens or 0)
    usage.output_tokens += int(output_tokens or 0)
    usage.cache_read_tokens += int(cache_read or 0)
    usage.cache_write_tokens += int(cache_write or 0)


def report_anthropic(usage: object) -> None:
    """Anthropic's `input_tokens` leaves cached text out; add it back."""
    read = int(getattr(usage, "cache_read_input_tokens", 0) or 0)
    write = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
    fresh = int(getattr(usage, "input_tokens", 0) or 0)
    report(
        fresh + read + write,
        getattr(usage, "output_tokens", 0),
        cache_read=read,
        cache_write=write,
    )


def report_openai(usage: object | None) -> None:
    if usage is None:
        return
    details = getattr(usage, "prompt_tokens_details", None)
    report(
        getattr(usage, "prompt_tokens", 0),
        getattr(usage, "completion_tokens", 0),
        cache_read=getattr(details, "cached_tokens", 0) if details else 0,
    )


def report_gemini(usage: object | None) -> None:
    if usage is None:
        return
    report(
        getattr(usage, "prompt_token_count", 0),
        int(getattr(usage, "candidates_token_count", 0) or 0)
        + int(getattr(usage, "thoughts_token_count", 0) or 0),
    )
