# -*- coding: utf-8 -*-
"""Claude Code 本地 JSONL 会话日志解析器。"""

from __future__ import annotations

import glob
import json
import os

from ..models import UsageEvent, make_event, parse_iso_to_ts


def discover_targets(base_dirs: list[str]) -> list[tuple[str, int, int, dict]]:
    """发现 Claude Code projects/**/*.jsonl 文件。"""
    targets: list[tuple[str, int, int, dict]] = []
    seen_paths: set[str] = set()
    for base in base_dirs:
        if not os.path.exists(base):
            continue
        proj_dir = os.path.join(base, "projects")
        search_root = proj_dir if os.path.exists(proj_dir) else base
        for fp in glob.glob(os.path.join(search_root, "**", "*.jsonl"), recursive=True):
            norm = os.path.normcase(os.path.abspath(fp))
            if norm in seen_paths:
                continue
            seen_paths.add(norm)
            try:
                st = os.stat(fp)
                targets.append((fp, st.st_mtime_ns, st.st_size, {}))
            except OSError:
                continue
    return targets


def parse_target(file_path: str, _meta: dict) -> list[UsageEvent]:
    """解析单个 Claude Code JSONL，按 msg_id 取最后一条流式定稿记录去重。"""
    session_id = os.path.splitext(os.path.basename(file_path))[0]
    by_msg_id: dict[str, tuple[int, str, dict]] = {}
    order: list[str] = []

    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            for idx, line in enumerate(f):
                if '"usage"' not in line or '"assistant"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("type") != "assistant":
                    continue
                msg = d.get("message")
                if not isinstance(msg, dict):
                    continue
                usage = msg.get("usage")
                if not isinstance(usage, dict):
                    continue
                ts_sec = parse_iso_to_ts(d.get("timestamp", ""))
                if ts_sec is None:
                    continue
                key = str(msg.get("id") or d.get("uuid") or f"line_{idx}")
                if key not in by_msg_id:
                    order.append(key)
                by_msg_id[key] = (ts_sec, str(msg.get("model") or "Unknown"), usage)
    except OSError:
        return []

    events: list[UsageEvent] = []
    for key in order:
        ts_sec, model, usage = by_msg_id[key]
        inp = int(usage.get("input_tokens") or 0)
        cr = int(usage.get("cache_read_input_tokens") or 0)
        cw = int(usage.get("cache_creation_input_tokens") or 0)
        out = int(usage.get("output_tokens") or 0)
        events.append(
            make_event(
                source="Claude Code",
                file_path=file_path,
                session_id=session_id,
                ts_sec=ts_sec,
                model=model,
                input_tokens=inp,
                cache_read_tokens=cr,
                cache_write_tokens=cw,
                output_tokens=out,
            )
        )
    return events
