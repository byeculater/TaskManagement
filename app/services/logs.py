from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import TaskLogChunk, TaskRun
from app.exceptions import AppError
from app.services import RunService


class LogService:
    @staticmethod
    def _log_file_path(run_id) -> Path:
        log_dir = Path(settings.log_dir)
        log_dir.mkdir(parents=True, exist_ok=True)
        return log_dir / f"{run_id}.log"

    @staticmethod
    def append(db: Session, run_id, text: str) -> None:
        if not text:
            return
        data = text.encode("utf-8")
        total_size = db.scalar(
            select(func.coalesce(func.sum(func.length(TaskLogChunk.content)), 0)).where(
                TaskLogChunk.run_id == run_id
            )
        ) or 0
        offset = int(total_size)
        remaining = data
        while remaining:
            chunk_size = min(len(remaining), settings.log_chunk_max_bytes)
            chunk = remaining[:chunk_size]
            remaining = remaining[chunk_size:]
            db.add(TaskLogChunk(run_id=run_id, byte_offset=offset, content=chunk))
            offset += chunk_size
        log_path = LogService._log_file_path(run_id)
        with log_path.open("ab") as f:
            f.write(data)
        db.commit()

    @staticmethod
    def read_page(db: Session, run_id, cursor: int, limit: int) -> tuple[str, int, bool]:
        RunService.get(db, run_id)
        if cursor < 0:
            raise AppError("INVALID_CURSOR", "cursor must be >= 0", 422)
        limit = min(max(limit, 1), settings.log_page_max_bytes)

        chunks = db.scalars(
            select(TaskLogChunk)
            .where(TaskLogChunk.run_id == run_id, TaskLogChunk.byte_offset >= cursor)
            .order_by(TaskLogChunk.byte_offset.asc())
        ).all()

        if not chunks and cursor == 0:
            log_path = LogService._log_file_path(run_id)
            if log_path.exists():
                content = log_path.read_bytes()[:limit]
                has_more = log_path.stat().st_size > limit
                return content.decode("utf-8", errors="replace"), len(content), has_more
            return "", 0, False

        collected = bytearray()
        next_cursor = cursor
        for chunk in chunks:
            if len(collected) >= limit:
                break
            start_in_chunk = max(0, cursor - chunk.byte_offset) if chunk.byte_offset < cursor else 0
            piece = chunk.content[start_in_chunk : start_in_chunk + (limit - len(collected))]
            collected.extend(piece)
            next_cursor = chunk.byte_offset + start_in_chunk + len(piece)

        total_size = db.scalar(
            select(func.coalesce(func.sum(func.length(TaskLogChunk.content)), 0)).where(
                TaskLogChunk.run_id == run_id
            )
        ) or 0
        has_more = next_cursor < total_size
        return bytes(collected).decode("utf-8", errors="replace"), next_cursor, has_more

    @staticmethod
    def read_tail(db: Session, run_id, lines: int) -> str:
        RunService.get(db, run_id)
        lines = min(max(lines, 1), settings.log_tail_max_lines)

        log_path = LogService._log_file_path(run_id)
        if log_path.exists():
            content = log_path.read_bytes()
        else:
            chunks = db.scalars(
                select(TaskLogChunk)
                .where(TaskLogChunk.run_id == run_id)
                .order_by(TaskLogChunk.byte_offset.asc())
            ).all()
            content = b"".join(c.content for c in chunks)

        if not content:
            return ""

        text = content.decode("utf-8", errors="replace")
        all_lines = text.splitlines(keepends=True)
        return "".join(all_lines[-lines:])
