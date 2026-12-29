"""Parse ``SKILL.md`` ``compatibility`` text and match against the host platform."""

from __future__ import annotations

import logging
import platform
import re

logger = logging.getLogger(__name__)

_ALIASES = {
    "darwin": "macos",
    "macos": "macos",
    "mac": "macos",
    "osx": "macos",
    "linux": "linux",
    "windows": "windows",
    "win": "windows",
    "win32": "windows",
}
_PLATFORM = r"(?:macos|linux|windows|darwin|osx|mac|win)"
_ONLY_PREFIX = re.compile(rf"^\s*(?P<platforms>{_PLATFORM}(?:\s*[,/]\s*{_PLATFORM})*)\s+only\b", re.I)
_ONLY_SUFFIX = re.compile(
    rf"^\s*only\s+(?:on\s+|for\s+)?(?P<platforms>{_PLATFORM}(?:\s*[,/]\s*{_PLATFORM})*)\b",
    re.I,
)
_SENTINEL = re.compile(r"\b(?:macos|linux|windows|darwin)\b", re.I)


def normalize_platform(system: str | None = None) -> str:
    """Return the canonical lowercase platform name for *system* (default: host)."""
    raw = (system or platform.system()).strip().lower()
    return _ALIASES.get(raw, raw)


def platform_requirement(compatibility: str | None) -> frozenset[str] | None:
    """Return allowed platforms for *compatibility*; ``None`` means no restriction.

    Only strict ``<platform> only`` / ``only on <platform>`` grammar is
    recognised. Free text fails open (returns ``None``) with a debug log.
    """
    if not compatibility or not isinstance(compatibility, str):
        return None
    first_line = compatibility.strip().splitlines()[0]
    head = re.split(r"\s*[—–;]\s*", first_line, maxsplit=1)[0].strip()
    for pattern in (_ONLY_PREFIX, _ONLY_SUFFIX):
        match = pattern.match(head)
        if match:
            raw = re.split(r"\s*[,/]\s*", match.group("platforms"))
            return frozenset(_ALIASES[p.strip().lower()] for p in raw)
    if _SENTINEL.search(head):
        logger.debug("Unrecognized compatibility grammar, fail-open: %r", compatibility)
    return None


def is_compatible(compatibility: str | None, *, system: str | None = None) -> bool:
    """Return ``True`` when *compatibility* allows the current (or given) platform."""
    required = platform_requirement(compatibility)
    if not required:
        return True
    return normalize_platform(system) in required


__all__ = [
    "is_compatible",
    "normalize_platform",
    "platform_requirement",
]
