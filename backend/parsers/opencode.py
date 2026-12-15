# -*- coding: utf-8 -*-
"""OpenCode SQLite 数据库 (opencode.db) 解析器。"""

from __future__ import annotations

import json
import os
import sqlite3

from ..models import UsageEvent, make_event


def discover_targets(db_paths: list[str]) -> list[tuple[str, int, int, dict]]:
    """发现 OpenCode opencode.db 文件。"""
    targets: list[tuple[str, int, int, dict]] = []
    seen: set[str] = set()
    for p in db_paths:
        if not os.path.exists(p):
            continue
        norm = os.path.normcase(os.path.abspath(p))
        if norm in seen:
            continue
        seen.add(norm)
        try:
            st = os.stat(p)
            mtime_ns = st.st_mtime_ns
            size = st.st_size
            wal = p + "-wal"
            if os.path.exists(wal):
                wst = os.stat(wal)
                mtime_ns = max(mtime_ns, wst.st_mtime_ns)
                size += wst.st_size
            targets.append((p, mtime_ns, size, {}))
        except OSError:
            continue
    return targets


def parse_target(db_path: str, _meta: dict) -> list[UsageEvent]:
    """解析 OpenCode message 表中的 assistant tokens（排除 error 记录）。"""
    events: list[UsageEvent] = []
    conn = None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
        rows = conn.execute(
            "SELECT session_id, time_created, data FROM message WHERE data LIKE '%\"tokens\"%'"
        ).fetchall()
        for sid, tc, data_str in rows:
            try:
                d = json.loads(data_str)
            except Exception:
                continue
            if d.get("role") != "assistant" or d.get("error"):
                continue
            tokens = d.get("tokens")
            if not isinstance(tokens, dict):
                continue
            ts_ms = (d.get("time") or {}).get("completed") or (d.get("time") or {}).get("created") or tc
            if not isinstance(ts_ms, (int, float)):
                continue
            ts_sec = int(ts_ms / 1000.0) if ts_ms > 1e12 else int(ts_ms)
            cache = tokens.get("cache") or {}
            inp = int(tokens.get("input") or 0)
            cr = int(cache.get("read") or 0)
            cw = int(cache.get("write") or 0)
            out = int(tokens.get("output") or 0) + int(tokens.get("reasoning") or 0)
            tot = int(tokens.get("total") or (inp + cr + cw + out))
            model = d.get("modelID") or "Unknown"
            events.append(
                make_event(
                    source="OpenCode",
                    file_path=db_path,
                    session_id=str(sid or ""),
                    ts_sec=ts_sec,
                    model=str(model),
                    input_tokens=inp,
                    cache_read_tokens=cr,
                    cache_write_tokens=cw,
                    output_tokens=out,
                    total_tokens=tot,
                )
            )
    except Exception:
        return []
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return events
