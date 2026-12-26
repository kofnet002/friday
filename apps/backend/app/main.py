import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.chat import router as chat_router
from app.api.coach import router as coach_router
from app.api.context import router as context_router
from app.api.health import router as health_router
from app.api.projects import router as projects_router
from app.api.sessions import router as sessions_router
from app.api.vision import router as vision_router
from app.api.ws_answer import router as ws_answer_router
from app.api.ws_coding import router as ws_coding_router
from app.api.ws_transcribe import router as ws_transcribe_router
from app.backup import backup_db
from app.db import init_db
from app.logging import configure_logging, log
from app.redis_client import close_redis
from app.security import ALLOWED_ORIGINS, LocalOnlyMiddleware
from app.transcripts import import_redis_transcripts

configure_logging()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await asyncio.to_thread(backup_db)
    await init_db()
    try:
        await import_redis_transcripts()
    except Exception as exc:  # retried on the next start
        log.warning("transcript.import_failed", error=str(exc))
    log.info("backend.startup", host="127.0.0.1", port=8000)
    yield
    await close_redis()
    log.info("backend.shutdown")


app = FastAPI(title="Friday Backend", version="0.0.1", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(ALLOWED_ORIGINS),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Added last so it runs first, ahead of CORS.
app.add_middleware(LocalOnlyMiddleware)

app.include_router(health_router)
app.include_router(coach_router)
app.include_router(chat_router)
app.include_router(context_router)
app.include_router(projects_router)
app.include_router(sessions_router)
app.include_router(vision_router)
app.include_router(ws_transcribe_router)
app.include_router(ws_answer_router)
app.include_router(ws_coding_router)


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    """Legacy alias kept for the desktop wait-on probe."""
    return {"status": "ok"}
