"""Preview uploaded text verbatim and reconstruct documents with only an index."""

from codecs import getincrementaldecoder
from os.path import splitext
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.library import LibraryChunk, LibraryDocument
from app.providers.storage import StorageProvider

PREVIEW_CHARS = 120_000


def _overlap(previous: str, current: str) -> int:
    # Old indexes used variable overlaps. Never trim punctuation or indentation.
    for length in range(min(len(previous), len(current), 200), 11, -1):
        if previous.endswith(current[:length]):
            return length
    return 0


async def preview_text(
    db: AsyncSession, document: LibraryDocument, *, user_id: UUID, storage: StorageProvider
) -> str:
    suffix = splitext(document.file_url)[1].lower()
    if (
        document.user_id == user_id
        and suffix in {".md", ".markdown", ".txt"}
        and document.file_url == f"users/{user_id}/library/{document.id}{suffix}"
    ):
        # Retrieval chunks intentionally overlap and cannot preserve every heading or blank line.
        try:
            raw = await storage.get(document.file_url)
            decoder = getincrementaldecoder("utf-8-sig")()
            limit = PREVIEW_CHARS * 4 + 3
            return decoder.decode(raw[:limit], final=len(raw) <= limit)[:PREVIEW_CHARS]
        except (FileNotFoundError, UnicodeDecodeError):
            pass

    rows = await db.stream(
        select(LibraryChunk.heading_path, LibraryChunk.content)
        .where(
            LibraryChunk.document_id == document.id,
            or_(LibraryChunk.user_id == user_id, LibraryChunk.visibility == "system"),
        )
        .order_by(LibraryChunk.chunk_index)
        .execution_options(yield_per=128)
    )
    parts: list[str] = []
    last_path: list[str] = []
    previous = ""
    size = 0
    try:
        async for heading_path, content in rows:
            path = heading_path.split(" > ") if heading_path else []
            if path != last_path:
                if parts:
                    parts.append("\n\n")
                    size += 2
                for depth, title in enumerate(path):
                    if path[: depth + 1] == last_path[: depth + 1]:
                        continue
                    heading = f"{'#' * min(depth + 2, 6)} {title}\n\n"
                    parts.append(heading)
                    size += len(heading)
                previous = ""
                last_path = path
            overlap = _overlap(previous, content)
            part = content[overlap:]
            if previous and not overlap:
                part = "\n\n" + part
            parts.append(part)
            size += len(part)
            previous = content
            if size >= PREVIEW_CHARS:
                break
    finally:
        await rows.close()
    return "".join(parts)[:PREVIEW_CHARS]
