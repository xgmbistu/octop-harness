"""Platform compatibility for skills (consumes the ``compatibility`` frontmatter field).

Only the conservative ``<platform> only`` form is recognised; any other free
text means "no platform restriction".
"""

from __future__ import annotations

import logging
import platform
import re
from collections.abc import Sequence

from deepagents.middleware.skills import SkillMetadata

logger = logging.getLogger(__name__)

_PLATFORM_ALIASES = {
    "macos": "macos",
    "darwin": "macos",
    "osx": "macos",
    "linux": "linux",
    "windows": "windows",
}
_ONLY_RE = re.compile(r"^\s*([a-z0-9]+(?:\s*[/,]\s*[a-z0-9]+)*)\s+only\b", re.IGNORECASE)
_BUILTIN_MARKER = "/_builtin_skills/"


def current_platform() -> str:
    """Normalized host platform: ``macos`` / ``linux`` / ``windows`` / lowercase raw name."""
    system = platform.system().lower()
    return _PLATFORM_ALIASES.get(system, system)


def parse_platform_constraint(compatibility: str | None) -> frozenset[str] | None:
    """Allowed platforms for a ``<platform> only`` declaration; ``None`` means unrestricted."""
    if not compatibility:
        return None
    match = _ONLY_RE.match(str(compatibility))
    if match is None:
        return None
    words = [w.lower() for w in re.split(r"[/,\s]+", match.group(1)) if w]
    if not words or any(w not in _PLATFORM_ALIASES for w in words):
        return None
    return frozenset(_PLATFORM_ALIASES[w] for w in words)


def is_platform_compatible(compatibility: str | None, platform_name: str | None = None) -> bool:
    allowed = parse_platform_constraint(compatibility)
    return allowed is None or (platform_name or current_platform()) in allowed


def unavailable_reason(compatibility: str | None, platform_name: str | None = None) -> str | None:
    """Human-readable reason when the skill is unusable on this platform, else ``None``."""
    current = platform_name or current_platform()
    allowed = parse_platform_constraint(compatibility)
    if allowed is None or current in allowed:
        return None
    return f"requires {'/'.join(sorted(allowed))} (current: {current})"


def filter_platform_incompatible(
    skills: Sequence[SkillMetadata],
    platform_name: str | None = None,
) -> list[SkillMetadata]:
    """Drop builtin skills whose ``compatibility`` excludes the platform.

    User skills are never filtered. Nothing is persisted; applied per render.
    """
    current = platform_name or current_platform()
    kept: list[SkillMetadata] = []
    for skill in skills:
        path = str(skill.get("path") or "").replace("\\", "/")
        compat = skill.get("compatibility")
        if _BUILTIN_MARKER in path and not is_platform_compatible(compat, current):
            logger.debug("skip skill %s: compatibility=%r, platform=%s", skill.get("name"), compat, current)
            continue
        kept.append(skill)
    return kept


__all__ = [
    "current_platform",
    "filter_platform_incompatible",
    "is_platform_compatible",
    "parse_platform_constraint",
    "unavailable_reason",
]
