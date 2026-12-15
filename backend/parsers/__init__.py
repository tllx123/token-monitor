# -*- coding: utf-8 -*-
"""解析器注册与默认扫描目录发现。"""

from __future__ import annotations

import os
from typing import Callable

from . import antigravity, claude_code, codex, gemini_cli, opencode, workbuddy

HOME_DIR = os.path.expanduser("~")

DEFAULT_SOURCES: dict[str, dict] = {
    "Antigravity": {
        "label": "Antigravity",
        "dirs": [
            os.path.join(HOME_DIR, ".gemini", "antigravity"),
            os.path.join(HOME_DIR, ".gemini", "antigravity-ide"),
        ],
    },
    "WorkBuddy": {
        "label": "WorkBuddy",
        "dirs": [os.path.join(HOME_DIR, ".workbuddy")],
    },
    "CodeBuddy": {
        "label": "CodeBuddy",
        "dirs": [os.path.join(HOME_DIR, ".codebuddy")],
    },
    "Claude Code": {
        "label": "Claude Code",
        "dirs": [os.path.join(HOME_DIR, ".claude")],
    },
    "Codex": {
        "label": "Codex",
        "dirs": [
            os.path.join(HOME_DIR, ".codex"),
            os.path.join(HOME_DIR, ".antigravity_cockpit", "codex_session_usage.sqlite"),
        ],
    },
    "OpenCode": {
        "label": "OpenCode",
        "dirs": [os.path.join(HOME_DIR, ".local", "share", "opencode", "opencode.db")],
    },
    "Gemini CLI": {
        "label": "Gemini CLI",
        "dirs": [os.path.join(HOME_DIR, ".gemini", "tmp")],
    },
}


def get_source_targets(source: str, custom_dirs: list[str] | None = None) -> tuple[list[tuple[str, int, int, dict]], Callable]:
    """根据数据源名称返回 (目标文件列表, 单文件解析函数)。"""
    defaults = list(DEFAULT_SOURCES.get(source, {}).get("dirs", []))
    all_dirs = defaults + [d for d in (custom_dirs or []) if d]

    if source == "Antigravity":
        return antigravity.discover_targets(all_dirs), antigravity.parse_target
    if source in ("WorkBuddy", "CodeBuddy"):
        return workbuddy.discover_targets(source, all_dirs), workbuddy.parse_target
    if source == "Claude Code":
        return claude_code.discover_targets(all_dirs), claude_code.parse_target
    if source == "Codex":
        dir_paths = [p for p in all_dirs if not p.lower().endswith(".sqlite")]
        db_paths = [p for p in all_dirs if p.lower().endswith(".sqlite")]
        return codex.discover_targets(dir_paths, db_paths), codex.parse_target
    if source == "OpenCode":
        return opencode.discover_targets(all_dirs), opencode.parse_target
    if source == "Gemini CLI":
        return gemini_cli.discover_targets(all_dirs), gemini_cli.parse_target
    return [], lambda *_a: []
