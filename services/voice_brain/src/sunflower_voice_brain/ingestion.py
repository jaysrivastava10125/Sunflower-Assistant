"""Chunking and material ingestion for Study Mode (plain text/Markdown/code + optional PDF)."""

from __future__ import annotations

from pathlib import Path

TEXT_EXTENSIONS = {".md", ".txt", ".py", ".js", ".ts", ".json", ".csv", ".rst"}


def chunk_text(text: str, max_chars: int = 1200, overlap: int = 150) -> list[str]:
    cleaned = text.strip()
    if not cleaned:
        return []
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if overlap < 0 or overlap >= max_chars:
        raise ValueError("overlap must be >= 0 and < max_chars")

    if len(cleaned) <= max_chars:
        return [cleaned]

    chunks: list[str] = []
    start = 0
    step = max_chars - overlap
    while start < len(cleaned):
        end = min(len(cleaned), start + max_chars)
        chunk = cleaned[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(cleaned):
            break
        start += step
    return chunks


def ingest_material(path: Path, max_chars: int = 1200, overlap: int = 150) -> list[str]:
    suffix = path.suffix.lower()
    if suffix in TEXT_EXTENSIONS:
        return chunk_text(path.read_text(encoding="utf-8", errors="replace"), max_chars, overlap)
    if suffix == ".pdf":
        try:
            import pymupdf  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ImportError(
                "PDF ingestion requires the optional 'pdf' extra (pymupdf). "
                "Install it onto D: drive when ready."
            ) from exc
        doc = pymupdf.open(str(path))
        full_text = "\n\n".join(page.get_text("text") for page in doc)
        doc.close()
        return chunk_text(full_text, max_chars, overlap)
    raise ValueError(f"Unsupported study material format: {suffix}")
