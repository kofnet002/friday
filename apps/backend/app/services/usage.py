"""Cost tracking for LLM calls.

Token counts come from the provider where it reports them (see metering.py);
only the subscription CLI is still estimated. Prices are public list figures;
adjust if your billing report shows otherwise."""

from __future__ import annotations

from app.db import log_usage
from app.logging import log
from app.services.metering import TokenUsage

# USD per 1M tokens. Rough approximations; refine as needed.
PRICING: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash": (0.075, 0.30),
    "gemini-2.5-flash-lite": (0.0375, 0.15),
    "gemini-2.5-pro": (1.25, 5.00),
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "deepseek-chat": (0.14, 0.28),
    "deepseek-reasoner": (0.55, 2.19),
    # Claude (Anthropic) list prices. Output includes thinking tokens, which
    # the API transport reports in usage.output_tokens.
    "claude-fable-5-2": (8.00, 40.00),
    "claude-opus-5-6": (4.00, 20.00),
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-4-8": (5.00, 25.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-4-5": (1.00, 5.00),
}

# Rough fixed overhead (tokens) for the answer system prompt + session
# context (resume / job framing). The streamed answer call's true input is
# system + context + question + thread; only the latter parts are cheap to
# measure exactly, so this constant covers the rest. Keeps the cost pill
# from wildly under-counting answer spend.
ANSWER_PROMPT_OVERHEAD_TOKENS = 2500

# Vision token approximation: Gemini charges per-image by tile count. A single
# full-display screenshot at <=1920px maps to roughly 1000-1500 tokens.
VISION_IMAGE_TOKENS = 1500


# Cached prompt text, as a multiple of the input price. Unlisted: full price.
_CACHE_READ_RATE: tuple[tuple[str, float], ...] = (
    ("claude-fable-5-2", 0.025),
    ("claude-fable-5-1", 0.025),
    ("claude-opus-5-6", 0.05),
    ("claude-opus-5-5", 0.05),
    ("claude-sonnet-5-6", 0.05),
    ("claude-sonnet-5-5", 0.05),
    ("claude-", 0.1),
    ("gpt-4o", 0.5),
)
_CACHE_WRITE_RATE = 1.25  # Anthropic's 5-minute cache; nobody else reports writes
# Haiku 5.5 charges five times as much for prompts over 100K tokens.
_HAIKU_LONG_PROMPT = 100_000


def _cost(
    model: str,
    input_tokens: int,
    output_tokens: int | None,
    *,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float | None:
    """`input_tokens` is the whole prompt, cached parts included."""
    price = PRICING.get(model)
    if not price:
        return None
    in_rate, out_rate = price
    if model == "claude-haiku-5-5" and input_tokens > _HAIKU_LONG_PROMPT:
        in_rate, out_rate = in_rate * 5, out_rate * 5
    read_rate = next((r for prefix, r in _CACHE_READ_RATE if model.startswith(prefix)), 1.0)
    fresh = max(0, input_tokens - cache_read_tokens - cache_write_tokens)
    billed = fresh + cache_read_tokens * read_rate + cache_write_tokens * _CACHE_WRITE_RATE
    total = billed / 1_000_000 * in_rate
    if output_tokens is not None:
        total += output_tokens / 1_000_000 * out_rate
    return round(total, 6)


def _cache(usage: TokenUsage | None) -> dict[str, int]:
    if usage is None or not usage.reported:
        return {}
    return {
        "cache_read_tokens": usage.cache_read_tokens,
        "cache_write_tokens": usage.cache_write_tokens,
    }


async def record_vision_call(
    *,
    session_id: str,
    model: str,
    output_tokens: int | None = None,
    prompt_text_tokens: int = 0,
    provider: str = "gemini",
    usage: TokenUsage | None = None,
) -> None:
    input_tokens = VISION_IMAGE_TOKENS + prompt_text_tokens
    if usage is not None and usage.reported:
        input_tokens, output_tokens = usage.input_tokens, usage.output_tokens
    cost = _cost(model, input_tokens, output_tokens, **_cache(usage))
    await log_usage(
        session_id=session_id,
        kind="vision_extract",
        provider=provider,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost,
        cache_read_tokens=usage.cache_read_tokens if usage else None,
    )
    log.info(
        "usage.vision",
        session_id=session_id,
        provider=provider,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost,
    )


async def record_solution_call(
    *,
    session_id: str,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int | None = None,
    usage: TokenUsage | None = None,
) -> None:
    if usage is not None and usage.reported:
        input_tokens, output_tokens = usage.input_tokens, usage.output_tokens
    cost = _cost(model, input_tokens, output_tokens, **_cache(usage))
    await log_usage(
        session_id=session_id,
        kind="coding_solution",
        provider=provider,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost,
        cache_read_tokens=usage.cache_read_tokens if usage else None,
    )
    log.info(
        "usage.solution",
        session_id=session_id,
        provider=provider,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost,
    )


async def record_qd_call(
    *,
    session_id: str,
    provider: str,
    model: str,
    kind: str,
    input_tokens: int,
    output_tokens: int | None = None,
) -> None:
    """Log a question-detection or follow-up classifier call.

    `kind` is "question_detection" or "follow_up" — distinct so usage
    summaries can break them apart. Both are typically tiny (few hundred
    tokens) but the detector now fires more often than the answer stream,
    so unrecorded they'd silently grow into a real cost wedge.
    """
    cost = _cost(model, input_tokens, output_tokens)
    await log_usage(
        session_id=session_id,
        kind=kind,
        provider=provider,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost,
    )
    log.info(
        "usage.qd",
        session_id=session_id,
        provider=provider,
        model=model,
        kind=kind,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost,
    )


async def record_answer_call(
    *,
    session_id: str,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int | None = None,
    usage: TokenUsage | None = None,
) -> None:
    """Log a copilot answer-stream call. Previously /ws/answer recorded
    nothing — the cost pill saw vision + coding spend but every streamed
    answer was free as far as it knew, which understated a live session's
    cost by the largest single component."""
    if usage is not None and usage.reported:
        input_tokens, output_tokens = usage.input_tokens, usage.output_tokens
    cost = _cost(model, input_tokens, output_tokens, **_cache(usage))
    await log_usage(
        session_id=session_id,
        kind="answer",
        provider=provider,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost,
        cache_read_tokens=usage.cache_read_tokens if usage else None,
    )
    log.info(
        "usage.answer",
        session_id=session_id,
        provider=provider,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost,
    )
