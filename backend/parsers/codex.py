# -*- coding: utf-8 -*-
"""OpenAI Codex 本地会话与 SQLite 用量解析器。"""

from __future__ import annotations

import glob
import json
import os
import sqlite3

from ..models import UsageEvent, make_event, parse_iso_to_ts


def discover_targets(base_dirs: list[str], cockpit_dbs: list[str] | None = None) -> list[tuple[str, int, int, dict]]:
    """发现 Codex jsonl 会话文件及 codex_session_usage.sqlite。"""
    targets: list[tuple[str, int, int, dict]] = []
    seen_paths: set[str] = set()

    for base in base_dirs:
        if not os.path.exists(base):
            continue
        for sub in ("sessions", "archived_sessions"):
            p = os.path.join(base, sub)
            if not os.path.exists(p):
                continue
            for fp in glob.glob(os.path.join(p, "**", "*.jsonl"), recursive=True):
                norm = os.path.normcase(os.path.abspath(fp))
                if norm in seen_paths:
                    continue
                seen_paths.add(norm)
                try:
                    st = os.stat(fp)
                    targets.append((fp, st.st_mtime_ns, st.st_size, {"kind": "jsonl"}))
                except OSError:
                    continue

    for dbp in (cockpit_dbs or []):
        if not os.path.exists(dbp):
            continue
        norm = os.path.normcase(os.path.abspath(dbp))
        if norm in seen_paths:
            continue
        seen_paths.add(norm)
        try:
            st = os.stat(dbp)
            mtime_ns = st.st_mtime_ns
            size = st.st_size
            wal = dbp + "-wal"
            if os.path.exists(wal):
                wst = os.stat(wal)
                mtime_ns = max(mtime_ns, wst.st_mtime_ns)
                size += wst.st_size
            targets.append((dbp, mtime_ns, size, {"kind": "cockpit_sqlite"}))
        except OSError:
            continue

    return targets


def parse_target(file_path: str, meta: dict) -> list[UsageEvent]:
    """解析 Codex 数据源，注意 Codex 的 input_tokens 已包含 cached_input_tokens，需扣除避免重复。"""
    if meta.get("kind") == "cockpit_sqlite":
        return _parse_cockpit_sqlite(file_path)
    return _parse_codex_jsonl(file_path)


def _parse_cockpit_sqlite(db_path: str) -> list[UsageEvent]:
    events: list[UsageEvent] = []
    conn = None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
        seen_req: set[str] = set()
        rows = conn.execute(
            "SELECT request_id, session_id, model, timestamp, input_tokens, cached_input_tokens, output_tokens "
            "FROM session_usage_events"
        ).fetchall()
        for req_id, sid, model, ts, inp, cached, out in rows:
            if req_id and req_id in seen_req:
                continue
            if req_id:
                seen_req.add(req_id)
            if not isinstance(ts, (int, float)):
                continue
            ts_sec = int(ts / 1000.0) if ts > 1e12 else int(ts)
            inp_i = int(inp or 0)
            cr_i = int(cached or 0)
            uncached = max(0, inp_i - cr_i)
            out_i = int(out or 0)
            events.append(
                make_event(
                    source="Codex",
                    file_path=db_path,
                    session_id=str(sid or ""),
                    ts_sec=ts_sec,
                    model=str(model or "Unknown"),
                    input_tokens=uncached,
                    cache_read_tokens=cr_i,
                    cache_write_tokens=0,
                    output_tokens=out_i,
                    total_tokens=uncached + cr_i + out_i,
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


def _parse_codex_jsonl(file_path: str) -> list[UsageEvent]:
    session_id = os.path.splitext(os.path.basename(file_path))[0]
    current_model = "gpt-5-codex"
    last_total: tuple[int, int, int] | None = None
    events: list[UsageEvent] = []
    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                payload = d.get("payload") or {}
                if d.get("type") == "turn_context" and isinstance(payload, dict):
                    if payload.get("model"):
                        current_model = str(payload["model"])
                if d.get("type") == "event_msg" and isinstance(payload, dict) and payload.get("type") == "token_count":
                    info = payload.get("info") or {}
                    usage = info.get("last_token_usage")
                    if not usage and info.get("total_token_usage"):
                        tu = info["total_token_usage"]
                        cur = (int(tu.get("input_tokens") or 0), int(tu.get("cached_input_tokens") or 0), int(tu.get("output_tokens") or 0))
                        if last_total is not None:
                            usage = {
                                "input_tokens": max(0, cur[0] - last_total[0]),
                                "cached_input_tokens": max(0, cur[1] - last_total[1]),
                                "output_tokens": max(0, cur[2] - last_total[2]),
                            }
                        else:
                            usage = {
                                "input_tokens": cur[0],
                                "cached_input_tokens": cur[1],
                                "output_tokens": cur[2],
                            }
                        last_total = cur
                    if not usage:
                        continue
                    ts_sec = parse_iso_to_ts(d.get("timestamp", ""))
                    if ts_sec is None:
                        continue
                    inp_i = int(usage.get("input_tokens") or 0)
                    cr_i = int(usage.get("cached_input_tokens") or 0)
                    uncached = max(0, inp_i - cr_i)
                    out_i = int(usage.get("output_tokens") or 0)
                    events.append(
                        make_event(
                            source="Codex",
                            file_path=file_path,
                            session_id=session_id,
                            ts_sec=ts_sec,
                            model=current_model,
                            input_tokens=uncached,
                            cache_read_tokens=cr_i,
                            cache_write_tokens=0,
                            output_tokens=out_i,
                        )
                    )
    except OSError:
        return []
    return events
