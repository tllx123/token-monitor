# -*- coding: utf-8 -*-
"""Gemini CLI 本地 JSON 会话日志 (.gemini/tmp) 解析器。"""

from __future__ import annotations

import glob
import json
import os

from ..models import UsageEvent, make_event, parse_iso_to_ts


def discover_targets(base_dirs: list[str]) -> list[tuple[str, int, int, dict]]:
    """发现 Gemini CLI .gemini/tmp/**/*.json 会话文件。"""
    targets: list[tuple[str, int, int, dict]] = []
    seen: set[str] = set()
    for base in base_dirs:
        if not os.path.exists(base):
            continue
        for fp in glob.glob(os.path.join(base, "**", "*.json"), recursive=True):
            norm = os.path.normcase(os.path.abspath(fp))
            if norm in seen:
                continue
            seen.add(norm)
            try:
                st = os.stat(fp)
                targets.append((fp, st.st_mtime_ns, st.st_size, {}))
            except OSError:
                continue
    return targets


def parse_target(file_path: str, _meta: dict) -> list[UsageEvent]:
    """解析 Gemini CLI 会话 JSON；tokens.input 已包含 tokens.cached，需扣减后拆分。"""
    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            data = json.load(f)
    except Exception:
        return []
    if not isinstance(data, dict):
        return []
    msgs = data.get("messages")
    if not isinstance(msgs, list):
        return []
    sid = str(data.get("sessionId") or os.path.splitext(os.path.basename(file_path))[0])
    events: list[UsageEvent] = []
    for m in msgs:
        if not isinstance(m, dict):
            continue
        toks = m.get("tokens")
        if not isinstance(toks, dict):
            continue
        ts_sec = parse_iso_to_ts(m.get("timestamp", ""))
        if ts_sec is None:
            continue
        raw_inp = int(toks.get("input") or 0)
        cached = int(toks.get("cached") or 0)
        uncached = max(0, raw_inp - cached)
        out = int(toks.get("output") or 0) + int(toks.get("thoughts") or 0) + int(toks.get("tool") or 0)
        events.append(
            make_event(
                source="Gemini CLI",
                file_path=file_path,
                session_id=sid,
                ts_sec=ts_sec,
                model=str(m.get("model") or "gemini"),
                input_tokens=uncached,
                cache_read_tokens=cached,
                cache_write_tokens=0,
                output_tokens=out,
            )
        )
    return events
