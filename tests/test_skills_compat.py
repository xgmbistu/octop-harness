"""Tests for platform-compatibility filtering of builtin skills."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from langchain.agents.middleware import ModelRequest
from langchain_core.messages import SystemMessage

from octop_harness.config import HarnessAgentConfig
from octop_harness.middleware.skill_filter import SkillFilterMiddleware
from octop_harness.skills.catalog import _summary_dict
from octop_harness.skills.compat import (
    current_platform,
    filter_platform_incompatible,
    is_platform_compatible,
    unavailable_reason,
)


@pytest.mark.parametrize(
    ("compatibility", "platform_name", "expected"),
    [
        ("macos only", "macos", True),
        ("macos only", "linux", False),
        ("macos only — requires Reminders.app and remindctl CLI", "linux", False),
        ("MacOS Only", "linux", False),
        ("darwin only", "windows", False),
        ("macos/linux only", "linux", True),
        (None, "linux", True),
        ("", "linux", True),
        ("requires Python 3.10", "linux", True),
        ("linux only", "linux", True),
        ("linux only", "macos", False),
    ],
)
def test_is_platform_compatible(compatibility: str | None, platform_name: str, expected: bool) -> None:
    assert is_platform_compatible(compatibility, platform_name) is expected


@pytest.mark.parametrize(
    ("system", "expected"),
    [("Darwin", "macos"), ("Linux", "linux"), ("Windows", "windows"), ("FreeBSD", "freebsd")],
)
def test_current_platform(system: str, expected: str) -> None:
    with patch("octop_harness.skills.compat.platform.system", return_value=system):
        assert current_platform() == expected


def test_unavailable_reason() -> None:
    assert unavailable_reason("macos only", "linux") == "requires macos (current: linux)"
    assert unavailable_reason("macos only", "macos") is None
    assert unavailable_reason(None, "linux") is None


def _skill(name: str, path: str, compatibility: str | None) -> dict[str, object]:
    return {
        "name": name,
        "description": "d",
        "path": path,
        "license": None,
        "compatibility": compatibility,
        "metadata": {},
        "allowed_tools": [],
    }


def test_filter_only_builtin_skills() -> None:
    skills = [
        _skill("apple-notes", "/_builtin_skills/apple-notes/SKILL.md", "macos only"),
        _skill("web-search", "/_builtin_skills/web-search/SKILL.md", None),
        _skill("mine", "/skills/mine/SKILL.md", "macos only"),
    ]
    kept = filter_platform_incompatible(skills, "linux")  # type: ignore[arg-type]
    assert [s["name"] for s in kept] == ["web-search", "mine"]
    assert len(filter_platform_incompatible(skills, "macos")) == 3  # type: ignore[arg-type]


def test_summary_dict_exposes_availability_without_touching_enabled() -> None:
    meta = {"name": "apple-notes", "compatibility": "macos only"}
    with patch("octop_harness.skills.catalog.current_platform", return_value="linux"):
        row = _summary_dict("apple-notes", meta, enabled=True, kind="builtin")
    assert row["enabled"] is True
    assert row["available"] is False
    assert row["unavailable_reason"] == "requires macos (current: linux)"
    with patch("octop_harness.skills.catalog.current_platform", return_value="macos"):
        row = _summary_dict("apple-notes", meta, enabled=False, kind="builtin")
    assert row["enabled"] is False
    assert row["available"] is True
    assert row["unavailable_reason"] is None


def test_middleware_drops_incompatible_builtin_and_keeps_config() -> None:
    skills = [
        _skill("apple-notes", "/_builtin_skills/apple-notes/SKILL.md", "macos only"),
        _skill("web-search", "/_builtin_skills/web-search/SKILL.md", None),
    ]
    config = HarnessAgentConfig()
    request = ModelRequest(
        model=MagicMock(),
        messages=[],
        system_message=SystemMessage(content="Base"),
        tool_choice=None,
        tools=[],
        response_format=None,
        state={"skills_metadata": skills, "messages": []},
        runtime=MagicMock(),
        model_settings={},
    )
    with patch("octop_harness.skills.compat.current_platform", return_value="linux"):
        out = SkillFilterMiddleware(config=config)._apply_filter(request)
    assert [s["name"] for s in out.state["skills_metadata"]] == ["web-search"]
    assert not config.skills_disabled
