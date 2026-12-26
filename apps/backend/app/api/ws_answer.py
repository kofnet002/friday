from __future__ import annotations

import asyncio
import base64
import binascii
import json
import time
from typing import Any, Literal

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.db import append_qa, get_session
from app.logging import log
from app.prompts.answer_generation import AnswerContext, PriorTurn
from app.redis_client import (
    get_current_screen_images,
    get_screen_context,
    get_screen_image,
    get_screen_image_label,
    get_screen_references,
    set_last_answer,
)
from app.services import latency
from app.services.answer import Provider, claude_answer_model, stream_answer
from app.services.claude_api import normalize_claude_model
from app.services.coach import job_fit_text
from app.services.limits import check_token_budget
from app.services.metering import TokenUsage, meter
from app.services.project_context import (
    find_session_code,
    has_scanned_code,
    load_project_contexts,
)
from app.services.screen_memory import answer_image_keys
from app.services.timings import Metric, record_timing
from app.services.usage import ANSWER_PROMPT_OVERHEAD_TOKENS, record_answer_call
from app.settings import settings
from app.transcripts import recent_transcript_text

router = APIRouter()

# A speculative answer (started at the interviewer's EagerEndOfTurn) is only
# persisted once the client confirms the question with {"type": "commit"}.
# If the confirmation never comes the answer is dropped, not saved.
SPECULATIVE_COMMIT_TIMEOUT_S = 30.0

# Window of transcript automatically included as `recent_conversation` if the
# client doesn't pass one explicitly. Roomier than question-detection's 30s so
# the answer can ground in surrounding context.
ANSWER_TRANSCRIPT_WINDOW_S = 60.0


_Role = Literal["user", "assistant"]


def _extract_role_content(msg: Any) -> tuple[_Role | None, str | None]:
    if not isinstance(msg, dict):
        return None, None
    role = msg.get("role")
    content = msg.get("content")
    if role != "user" and role != "assistant":
        return None, None
    if not isinstance(content, str):
        return None, None
    return role, content


def _last_user_index(messages: list[Any]) -> int | None:
    for i in range(len(messages) - 1, -1, -1):
        role, _ = _extract_role_content(messages[i])
        if role == "user":
            return i
    return None


def resolve_screen_context(override: dict[str, Any], stored: str | None) -> str | None:
    """Pick the screen context for an answer.

    The backend's stored context is authoritative: it is written before a
    screen question is published (so it can't lag a scan) and includes
    remembered passages. The renderer's copy is only a fallback for when Redis
    is unavailable. An explicit empty string means screen capture is off.
    """
    if "screen_context" in override and override.get("screen_context") == "":
        return None
    return stored or override.get("screen_context") or None


async def load_answer_images(
    session_id: str, *, from_screen: bool
) -> tuple[list[tuple[bytes, str]], int]:
    """Kept screenshots (charts/diagrams) to attach to an answer, each with its
    label ("" if none): the current screen's, plus remembered passages' for a
    question read off the screen — and how many were wanted. Missing or
    undecodable images are dropped (so fewer may load than were wanted);
    Redis errors yield ([], 0)."""
    try:
        current = await get_current_screen_images(session_id)
        refs = await get_screen_references(session_id)
        keys = answer_image_keys(current, refs, include_references=from_screen)
        images: list[tuple[bytes, str]] = []
        for key in keys:
            data = await get_screen_image(session_id, key)
            if not data:
                continue
            try:
                decoded = base64.b64decode(data)
            except (binascii.Error, ValueError) as exc:
                log.warning(
                    "ws_answer.screen_image_decode_failed",
                    session_id=session_id,
                    key=key,
                    error=str(exc),
                )
                continue
            images.append((decoded, await get_screen_image_label(session_id, key) or ""))
        return images, len(keys)
    except Exception as exc:  # noqa: BLE001 - screenshots are optional
        log.warning("ws_answer.screen_images_failed", session_id=session_id, error=str(exc))
        return [], 0


def screen_visuals_state(
    loaded: int, wanted: int
) -> Literal["attached", "partial", "unavailable"] | None:
    """How the answer is told about the page's kept screenshots: all sent,
    some sent (the rest failed to load), none could be loaded, or none kept."""
    if not wanted:
        return None
    if not loaded:
        return "unavailable"
    return "attached" if loaded >= wanted else "partial"


@router.websocket("/ws/answer")
async def ws_answer(websocket: WebSocket, session_id: str | None = None) -> None:
    await websocket.accept()
    log.info("ws_answer.connect", session_id=session_id)

    in_flight: asyncio.Task[None] | None = None
    send_lock = asyncio.Lock()
    # candidate_id → set when the client commits that speculative question.
    commits: dict[str, asyncio.Event] = {}
    # candidate_id → the confirmed question wording sent with the commit. A
    # speculative answer is requested with the RAW turn text; history and
    # the follow-up context must record what was actually asked.
    committed_questions: dict[str, str] = {}

    async def send_json(payload: dict[str, Any]) -> None:
        async with send_lock:
            try:
                await websocket.send_text(json.dumps(payload))
            except Exception as exc:  # noqa: BLE001
                log.warning("ws_answer.send_failed", error=str(exc))

    async def run_stream(request: dict[str, Any]) -> None:
        # Echo the client's request_id on every event of this stream. One
        # socket serves one stream at a time, but a superseded stream's
        # trailing `cancelled` / tokens can still arrive after the client has
        # moved on — the id lets it drop them instead of corrupting the new
        # answer.
        requested_at = time.perf_counter()
        rid = request.get("request_id")
        request_id = rid if isinstance(rid, str) and rid else None

        async def send(payload: dict[str, Any]) -> None:
            if request_id is not None:
                payload["request_id"] = request_id
            await send_json(payload)

        provider: Provider = request.get("provider", "gemini")
        thread_id = request.get("thread_id") or None

        # Accept either the new threaded payload (messages: [...]) or the
        # legacy one-shot {question: "..."} shape. New shape wins when both
        # are present.
        raw_messages = request.get("messages")
        if isinstance(raw_messages, list) and raw_messages:
            # Split the thread into prior turns + current question. The
            # current question is the last user turn; everything before it
            # is history. Trailing assistant turns (in-flight from a prior
            # cancel) are dropped — we only want completed turns as context.
            tail_idx = _last_user_index(raw_messages)
            if tail_idx is None:
                await send({"type": "error", "message": "no user turn in thread"})
                return
            question = str(raw_messages[tail_idx].get("content") or "").strip()
            prior_turns = tuple(
                PriorTurn(role=role, content=content)
                for msg in raw_messages[:tail_idx]
                for role, content in [_extract_role_content(msg)]
                if role and content
            )
        else:
            question = str(request.get("question") or "").strip()
            prior_turns = ()

        if not question:
            await send({"type": "error", "message": "empty question"})
            return

        # Pre-flight budget check.
        budget = await check_token_budget(session_id)
        if not budget.ok:
            # Mirror of ws_coding: budget bounces must be visible in logs.
            log.warning(
                "ws_answer.limit_exceeded",
                session_id=session_id,
                used=budget.used,
                limit=budget.limit,
            )
            await send(
                {
                    "type": "limit_exceeded",
                    "kind": "tokens",
                    "message": budget.message,
                    "used": budget.used,
                    "limit": budget.limit,
                }
            )
            return

        override = request.get("session_context") or {}
        persisted: dict[str, Any] = {}
        if session_id:
            persisted = await get_session(session_id) or {}

        recent_transcript = override.get("recent_transcript")
        if not recent_transcript and session_id:
            try:
                recent_transcript = await recent_transcript_text(
                    session_id, ANSWER_TRANSCRIPT_WINDOW_S
                )
            except Exception:  # noqa: BLE001
                recent_transcript = None

        projects = await load_project_contexts(session_id)
        stored_screen: str | None = None
        if session_id and override.get("screen_context") != "":
            try:
                stored_screen = await get_screen_context(session_id)
            except Exception:  # noqa: BLE001 - screen context is optional
                stored_screen = None
        screen_context = resolve_screen_context(override, stored_screen)
        # A question read off the screen (or a follow-up in such a thread)
        # also gets the remembered passages' screenshots.
        from_screen = bool(request.get("from_screen"))
        images: list[bytes] = []
        image_labels: list[str] = []
        wanted_images = 0
        if session_id and screen_context:
            loaded, wanted_images = await load_answer_images(session_id, from_screen=from_screen)
            images = [data for data, _ in loaded]
            image_labels = [label for _, label in loaded]
        # Which screenshots an answer saw, so "the chart wasn't visible" answers
        # can be traced to missing images vs. the model.
        log.info(
            "ws_answer.screen_images",
            session_id=session_id,
            from_screen=from_screen,
            has_screen_context=bool(screen_context),
            count=len(images),
            labels=image_labels,
        )
        context = AnswerContext(
            resume_text=override.get("resume_text") or persisted.get("resume_text"),
            extra_instructions=(
                override.get("extra_instructions") or persisted.get("extra_instructions")
            ),
            job_title=override.get("job_title") or persisted.get("job_title"),
            company=override.get("company") or persisted.get("company"),
            language=override.get("language") or persisted.get("language") or "en",
            recent_transcript=recent_transcript,
            screen_context=screen_context,
            screen_visuals=screen_visuals_state(len(images), wanted_images),
            prior_turns=prior_turns,
            projects=projects,
            has_code=await has_scanned_code(session_id),
            job_fit=job_fit_text(persisted.get("tailoring_json")),
            code_refs=await find_session_code(
                session_id,
                # Follow-ups ("why there?") lean on the thread's opening
                # question for retrieval keywords.
                " ".join([question, *(t.content for t in prior_turns if t.role == "user")]),
                contexts=projects,
                thread=" ".join(t.content for t in prior_turns),
                transcript=recent_transcript or "",
            ),
        )

        # Screen-originated answers carry the Screen panel's Claude model.
        claude_model = normalize_claude_model(request.get("claude_model"))
        auto_detected = bool(request.get("auto_detected", False))
        cid_raw = request.get("candidate_id")
        candidate_id = cid_raw if isinstance(cid_raw, str) and cid_raw else None
        commit_event = (
            commits.setdefault(candidate_id, asyncio.Event())
            if candidate_id is not None and request.get("speculative")
            else None
        )
        if provider == "gemini":
            model = settings.gemini_model
        elif provider == "deepseek":
            model = settings.deepseek_model
        elif provider == "claude":
            model = claude_answer_model(claude_model)
        else:
            model = settings.openai_model

        await send(
            {
                "type": "started",
                "question": question,
                "provider": provider,
                "thread_id": thread_id,
            }
        )
        # Track the effective provider — we report cost / usage against
        # whichever one actually produced tokens, not the user's original
        # selection. Mutated by the on_fallback hook below.
        effective_provider: Provider = provider
        effective_model = model

        async def _on_fallback(prev: Provider, nxt: Provider, reason: str) -> None:
            nonlocal effective_provider, effective_model
            effective_provider = nxt
            if nxt == "gemini":
                effective_model = settings.gemini_model
            elif nxt == "deepseek":
                effective_model = settings.deepseek_model
            elif nxt == "claude":
                effective_model = claude_answer_model(claude_model)
            else:
                effective_model = settings.openai_model
            await send(
                {
                    "type": "provider_changed",
                    "from": prev,
                    "to": nxt,
                    "reason": reason,
                }
            )
            log.info("answer.fallback", session_id=session_id, prev=prev, next=nxt)

        async def timed(metric: Metric) -> None:
            await record_timing(
                metric,
                (time.perf_counter() - requested_at) * 1000,
                session_id=session_id,
                provider=effective_provider,
                model=effective_model,
            )

        async def record_usage(usage: TokenUsage, text: str) -> None:
            if not session_id or not (usage.reported or text):
                return
            # chars/4 estimate, used only when the transport reports nothing
            # (the subscription CLI).
            chars = (
                len(question)
                + len(context.recent_transcript or "")
                + sum(len(t.content) for t in prior_turns)
                + sum(len(p.brief or "") + len(p.raw_text or "") for p in context.projects)
                + sum(len(r.code) for r in context.code_refs)
            )
            try:
                await record_answer_call(
                    session_id=session_id,
                    provider=effective_provider,
                    model=effective_model,
                    input_tokens=ANSWER_PROMPT_OVERHEAD_TOKENS + chars // 4,
                    output_tokens=max(1, len(text) // 4),
                    usage=usage,
                )
            except Exception as exc:
                log.warning("ws_answer.usage_failed", error=str(exc))

        collected: list[str] = []
        with meter() as usage:
            try:
                async for token in stream_answer(
                    provider,
                    question,
                    context,
                    on_fallback=_on_fallback,
                    claude_model=claude_model,
                    images=images or None,
                    image_labels=image_labels if images else None,
                    # Screen questions think first so the visible answer is final.
                    effort=settings.anthropic_screen_effort if from_screen else None,
                ):
                    if not collected:
                        await timed("first_token")
                        latency.describe(
                            candidate_id, session_id, effective_provider, effective_model
                        )
                        latency.mark(candidate_id, "first_token")
                    collected.append(token)
                    await send({"type": "token", "text": token})
                await send({"type": "done"})
                await timed("total")
            except asyncio.CancelledError:
                await send({"type": "cancelled"})
                raise
            except Exception as exc:  # noqa: BLE001
                log.error("ws_answer.stream_error", error=str(exc))
                await send({"type": "error", "message": str(exc)})
                return
            finally:
                # In `finally` because cancelled and discarded speculative
                # answers are billed too.
                await record_usage(usage, "".join(collected))

        if commit_event is not None and candidate_id is not None:
            try:
                await asyncio.wait_for(commit_event.wait(), SPECULATIVE_COMMIT_TIMEOUT_S)
            except TimeoutError:
                log.info("ws_answer.speculative_dropped", candidate_id=candidate_id)
                return
            finally:
                commits.pop(candidate_id, None)
            question = committed_questions.pop(candidate_id, "") or question

        answer_text = "".join(collected).strip()
        if answer_text and session_id:
            try:
                row_id = await append_qa(
                    session_id=session_id,
                    question=question,
                    answer=answer_text,
                    provider=effective_provider,
                    model=effective_model,
                    auto_detected=auto_detected,
                    thread_id=thread_id,
                )
                await send({"type": "saved", "id": row_id, "thread_id": thread_id})
            except Exception as exc:  # noqa: BLE001
                log.warning("ws_answer.save_failed", error=str(exc))
            # Cache the latest Q+A so the follow-up classifier gets real
            # answer context, not just the prior question. Best-effort —
            # Redis-down is fine; classifier degrades gracefully to
            # question-only context.
            try:
                await set_last_answer(session_id, question, answer_text)
            except Exception as exc:  # noqa: BLE001
                log.warning("ws_answer.qa_cache_failed", error=str(exc))

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                await send_json({"type": "error", "message": "invalid json"})
                continue
            kind = message.get("type")
            if kind == "question":
                # Cancel any in-flight stream before starting a new one.
                if in_flight and not in_flight.done():
                    in_flight.cancel()
                    try:
                        await in_flight
                    except (asyncio.CancelledError, Exception):  # noqa: BLE001
                        pass
                in_flight = asyncio.create_task(run_stream(message))
            elif kind == "commit":
                cid = message.get("candidate_id")
                if isinstance(cid, str) and cid:
                    final_q = message.get("question")
                    if isinstance(final_q, str) and final_q.strip():
                        committed_questions[cid] = final_q.strip()
                    commits.setdefault(cid, asyncio.Event()).set()
            elif kind == "cancel":
                if in_flight and not in_flight.done():
                    in_flight.cancel()
            elif kind == "ping":
                await send_json({"type": "pong"})
    except WebSocketDisconnect:
        log.info("ws_answer.disconnect", session_id=session_id)
    except Exception as exc:  # noqa: BLE001
        log.error("ws_answer.error", session_id=session_id, error=str(exc))
    finally:
        if in_flight and not in_flight.done():
            in_flight.cancel()
            try:
                await in_flight
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001
            pass
        log.info("ws_answer.closed", session_id=session_id)
