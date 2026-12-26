"""Save one ingested source, with its code index, into a project."""

from __future__ import annotations

import uuid
from typing import Any

from app.db import add_code_chunks, add_project_source
from app.services.context_sources import Ingested
from app.services.context_sources.code_index import CodeChunk
from app.services.context_sources.redact import redact


async def store_source(
    project_id: str,
    kind: str,
    item: Ingested,
    origin: str | None,
    code_chunks: list[CodeChunk] | None = None,
) -> dict[str, Any]:
    source_id = uuid.uuid4().hex
    text = redact(item.text)
    if code_chunks is not None:
        item.meta["code_chunks"] = len(code_chunks)
    await add_project_source(
        source_id=source_id,
        project_id=project_id,
        kind=kind,
        title=item.title,
        origin=origin,
        raw_text=text,
        meta=item.meta,
    )
    if code_chunks:
        await add_code_chunks(
            project_id=project_id, source_id=source_id, root=origin or "", chunks=code_chunks
        )
    return {
        "id": source_id,
        "kind": kind,
        "title": item.title,
        "chars": len(text),
        "code_chunks": len(code_chunks or []),
    }
