"""Tests for platform compatibility filtering of skills."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.messages import SystemMessage

from octop_harness.backends.workspace import BackendWorkspace
from octop_harness.config import HarnessAgentConfig
from octop_harness.middleware.skill_filter import SkillFilterMiddleware
from octop_harness.skills.catalog import list_skill_summaries
from octop_harness.skills.compatibility import (
    is_compatible,
    normalize_platform,
    platform_requirement,
)


class TestCompatibilityParsing:
    @pytest.mark.parametrize(
        ("compatibility", "expected"),
        [
            ("macos only", frozenset({"macos"})),
            ("macos only — requires Reminders.app and remindctl CLI", frozenset({"macos"})),
            ("MACOS ONLY", frozenset({"macos"})),
            ("Only on macOS", frozenset({"macos"})),
            ("macos, linux only", frozenset({"macos", "linux"})),
            ("linux only", frozenset({"linux"})),
            (None, None),
            ("", None),
            ("Requires remindctl CLI", None),
            ("Requires macOS and POSIX", None),
        ],
    )
    def test_platform_requirement(self, compatibility: str | None, expected: frozenset[str] | None) -> None:
        assert platform_requirement(compatibility) == expected

    @pytest.mark.parametrize(
        ("system", "expected"),
        [
            ("Darwin", "macos"),
            ("darwin", "macos"),
            ("macOS", "macos"),
            ("Linux", "linux"),
            ("Windows", "windows"),
            ("win32", "windows"),
        ],
    )
    def test_normalize_platform(self, system: str, expected: str) -> None:
        assert normalize_platform(system) == expected

    def test_is_compatible_matrix(self) -> None:
        assert is_compatible("macos only", system="Darwin") is True
        assert is_compatible("macos only", system="Linux") is False
        assert is_compatible("macos only", system="Windows") is False
        assert is_compatible("macos only", system="default") is False
        assert is_compatible("Requires remindctl CLI", system="Linux") is True
        assert is_compatible(None, system="Linux") is True


class TestCatalogCompatibility:
    async def _catalog(self, tmp_path: Path, *extra: str) -> Any:
        from deepagents.backends import FilesystemBackend

        backend = FilesystemBackend(root_dir=str(tmp_path), virtual_mode=False)
        ws = BackendWorkspace(backend, tmp_path)
        files = [
            (
                "_builtin_skills/apple-reminders/SKILL.md",
                b"---\nname: apple-reminders\ndescription: reminders\n"
                b"compatibility: macos only \xe2\x80\x94 requires Reminders.app and remindctl CLI\n---\n",
            ),
            (
                "_builtin_skills/web-search/SKILL.md",
                b"---\nname: web-search\ndescription: search\n---\n",
            ),
            (
                "_builtin_skills/gh-cli/SKILL.md",
                b"---\nname: gh-cli\ndescription: gh\ncompatibility: Requires the gh CLI\n---\n",
            ),
        ]
        await ws.aupload_many(files)
        return ws

    async def test_linux_hides_macos_only_skill(self, tmp_path: Path) -> None:
        ws = await self._catalog(tmp_path)
        rows = await list_skill_summaries(ws, system="Linux")
        by_slug = {row["slug"]: row for row in rows}
        reminders = by_slug["apple-reminders"]
        assert reminders["enabled"] is False
        assert reminders["available"] is False
        assert reminders["unavailable_reason"] == "platform_incompatible"
        assert reminders["compatibility"] == "macos only — requires Reminders.app and remindctl CLI"
        assert by_slug["web-search"]["enabled"] is True
        assert by_slug["web-search"]["available"] is True
        assert by_slug["web-search"]["unavailable_reason"] is None
        # Free-text compatibility is fail-open.
        assert by_slug["gh-cli"]["enabled"] is True

    async def test_darwin_keeps_macos_only_skill(self, tmp_path: Path) -> None:
        ws = await self._catalog(tmp_path)
        rows = await list_skill_summaries(ws, system="Darwin")
        by_slug = {row["slug"]: row for row in rows}
        assert by_slug["apple-reminders"]["enabled"] is True
        assert by_slug["apple-reminders"]["available"] is True
        assert by_slug["apple-reminders"]["unavailable_reason"] is None


class TestRenderFilterCompatibility:
    def _request(self, skills_metadata: list[dict[str, object]]) -> ModelRequest:
        return ModelRequest(
            model=MagicMock(),
            messages=[],
            system_message=SystemMessage(content="Base prompt"),
            tool_choice=None,
            tools=[],
            response_format=None,
            state={"skills_metadata": skills_metadata, "messages": []},
            runtime=MagicMock(),
            model_settings={},
        )

    def _filtered(self, monkeypatch: pytest.MonkeyPatch, system: str, metadata: list[dict[str, object]]) -> Any:
        monkeypatch.setattr("platform.system", lambda: system)
        mw = SkillFilterMiddleware(config=HarnessAgentConfig())
        captured: dict[str, object] = {}

        def handler(r: ModelRequest) -> ModelResponse:
            captured["metadata"] = r.state.get("skills_metadata")
            return ModelResponse(result=[])

        mw.wrap_model_call(self._request(metadata), handler)
        return captured["metadata"]

    def test_linux_drops_macos_only_skill(self, monkeypatch: pytest.MonkeyPatch) -> None:
        metadata = [
            {
                "name": "apple-reminders",
                "description": "reminders",
                "path": "/_builtin_skills/apple-reminders/SKILL.md",
                "license": "MIT",
                "compatibility": "macos only — requires Reminders.app and remindctl CLI",
                "metadata": {},
                "allowed_tools": [],
            },
            {
                "name": "web-search",
                "description": "search",
                "path": "/_builtin_skills/web-search/SKILL.md",
                "license": None,
                "compatibility": None,
                "metadata": {},
                "allowed_tools": [],
            },
        ]
        filtered = self._filtered(monkeypatch, "Linux", metadata)
        assert [s["name"] for s in filtered] == ["web-search"]

    def test_darwin_keeps_macos_only_skill(self, monkeypatch: pytest.MonkeyPatch) -> None:
        metadata = [
            {
                "name": "apple-reminders",
                "description": "reminders",
                "path": "/_builtin_skills/apple-reminders/SKILL.md",
                "license": "MIT",
                "compatibility": "macos only",
                "metadata": {},
                "allowed_tools": [],
            },
        ]
        filtered = self._filtered(monkeypatch, "Darwin", metadata)
        assert [s["name"] for s in filtered] == ["apple-reminders"]
