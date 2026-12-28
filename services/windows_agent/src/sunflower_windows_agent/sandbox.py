"""Strict filesystem sandbox resolving paths safely inside allowed roots."""

from __future__ import annotations

from pathlib import Path


class PathAccessDenied(PermissionError):
    """Raised when a requested path escapes configured allowed directories."""


def resolve_safe_path(user_path: str, allowed_roots: list[Path]) -> Path:
    """Resolve `user_path` and verify it sits inside one of `allowed_roots`."""
    if not user_path or not user_path.strip():
        raise PathAccessDenied("Empty path is not allowed")
    if not allowed_roots:
        raise PathAccessDenied("No allowed study roots configured")

    normalized = user_path.replace("\\", "/")
    resolved_roots = [root.resolve(strict=False) for root in allowed_roots]
    raw_path = Path(normalized)

    if raw_path.is_absolute():
        candidates = [raw_path.resolve(strict=False)]
    else:
        candidates = [(root / raw_path).resolve(strict=False) for root in resolved_roots]

    for candidate in candidates:
        for root in resolved_roots:
            try:
                if candidate.is_relative_to(root):
                    return candidate
            except ValueError:
                continue

    raise PathAccessDenied(f"Path outside allowed Sunflower roots: {user_path}")
