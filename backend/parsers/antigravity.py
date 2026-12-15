# -*- coding: utf-8 -*-
"""Antigravity 本地会话日志与 SQLite Protobuf 解析器。"""

from __future__ import annotations

import glob
import json
import os
import sqlite3
from collections import defaultdict

from ..models import UsageEvent, make_event, parse_iso_to_ts
from ..protobuf_utils import decode_gen_meta, decode_step_timestamp

# 将 transcript 中的 slug 与 SQLite 中的展示名统一归并
AG_NAME_MAP: dict[str, str] = {
    "gemini-4-hydrogen-high": "Gemini 4 Hydrogen (High)",
    "gemini-4-hydrogen-medium": "Gemini 4 Hydrogen (Medium)",
    "gemini-4-hydrogen-low": "Gemini 4 Hydrogen (Low)",
    "gemini-4-hydrogen-xhigh": "Gemini 4 Hydrogen (XHigh)",
    "gemini-4-hydrogen-tiered-high": "Gemini 4 Hydrogen Tiered (High)",
    "gemini-4-neon-high": "Gemini 4 Neon (High)",
    "gemini-4-neon-medium": "Gemini 4 Neon (Medium)",
    "gemini-4-neon-low": "Gemini 4 Neon (Low)",
    "gemini-4-carbon-high": "Gemini 4 Carbon (High)",
    "gemini-4-argon-high": "Gemini 4 Argon (High)",
    "gemini-4-argon-medium": "Gemini 4 Argon (Medium)",
    "gemini-4-argon-low": "Gemini 4 Argon (Low)",
    "gemini-flash-worker-agy": "Gemini Flash Worker",
    "gemini-pro-orchestrator-g1-pro": "Gemini Pro Orchestrator (G1 Pro)",
    "gemini-pro-orchestrator-neon": "Gemini Pro Orchestrator (Neon)",
    "gemini-3.8-flash-n": "Gemini 3.8 Flash (High)",
    "claude-sonnet-5-5-high": "Claude Sonnet 5.5 (High)",
    "claude-sonnet-5-5-medium": "Claude Sonnet 5.5 (Medium)",
    "claude-opus-5-5-high": "Claude Opus 5.5 (High)",
    "claude-opus-5-5-medium": "Claude Opus 5.5 (Medium)",
}


def normalize_ag_model(name: str) -> str:
    """规范化 Antigravity 模型名称。"""
    if not name:
        return "Unknown"
    return AG_NAME_MAP.get(name, name)


def _open_ro_sqlite(db_path: str) -> sqlite3.Connection:
    """以只读模式打开 SQLite 数据库，防止锁定正在运行的 IDE。"""
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)


def _load_db_model_map(db_path: str) -> tuple[dict[int, str], str]:
    """从 conversations/<cid>.db 的 gen_metadata 提取 step_index -> 模型名映射及主模型。"""
    if not os.path.exists(db_path):
        return {}, ""
    step_map: dict[int, str] = {}
    model_counts: dict[str, int] = defaultdict(int)
    conn = None
    try:
        conn = _open_ro_sqlite(db_path)
        for _, data in conn.execute("SELECT idx, data FROM gen_metadata"):
            res = decode_gen_meta(data)
            if not res:
                continue
            step_idxs, md, mr, _ = res
            mname = md or mr
            if mname:
                model_counts[mname] += 1
                for si in step_idxs:
                    step_map[si] = mname
    except Exception:
        pass
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    dominant = max(model_counts.items(), key=lambda x: x[1])[0] if model_counts else ""
    return step_map, dominant


def discover_targets(base_dirs: list[str]) -> list[tuple[str, int, int, dict]]:
    """
    发现 Antigravity 扫描目标单元。
    返回列表项: (virtual_file_path, mtime_ns, size, meta_dict)。
    优先使用主目录 `.gemini/antigravity`，旧版 `.gemini/antigravity-ide` 仅补充主目录不存在的 cid。
    """
    targets: list[tuple[str, int, int, dict]] = []
    seen_cids: set[str] = set()

    for base in base_dirs:
        if not os.path.exists(base):
            continue
        brain_dir = os.path.join(base, "brain")
        conv_dir = os.path.join(base, "conversations")

        tr_cids_in_base: set[str] = set()
        if os.path.exists(brain_dir):
            pattern = os.path.join(brain_dir, "*", ".system_generated", "logs", "transcript.jsonl")
            for tr_path in glob.glob(pattern):
                cid = os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(tr_path))))
                if cid in seen_cids:
                    continue
                seen_cids.add(cid)
                tr_cids_in_base.add(cid)
                try:
                    st = os.stat(tr_path)
                    db_path = os.path.join(conv_dir, f"{cid}.db")
                    mtime_ns = st.st_mtime_ns
                    size = st.st_size
                    if os.path.exists(db_path):
                        db_st = os.stat(db_path)
                        mtime_ns = max(mtime_ns, db_st.st_mtime_ns)
                    targets.append((
                        tr_path,
                        mtime_ns,
                        size,
                        {"kind": "transcript", "cid": cid, "db_path": db_path},
                    ))
                except OSError:
                    continue

        if os.path.exists(conv_dir):
            for db_path in glob.glob(os.path.join(conv_dir, "*.db")):
                cid = os.path.splitext(os.path.basename(db_path))[0]
                if cid in tr_cids_in_base or cid in seen_cids:
                    continue
                seen_cids.add(cid)
                try:
                    st = os.stat(db_path)
                    mtime_ns = st.st_mtime_ns
                    size = st.st_size
                    wal_path = db_path + "-wal"
                    if os.path.exists(wal_path):
                        wst = os.stat(wal_path)
                        mtime_ns = max(mtime_ns, wst.st_mtime_ns)
                        size += wst.st_size
                    targets.append((
                        db_path,
                        mtime_ns,
                        size,
                        {"kind": "db_only", "cid": cid},
                    ))
                except OSError:
                    continue

    return targets


def parse_target(file_path: str, meta: dict) -> list[UsageEvent]:
    """解析单个 Antigravity 会话单元（transcript.jsonl 或纯 SQLite .db）。"""
    kind = meta.get("kind")
    cid = meta.get("cid", "")
    if kind == "transcript":
        return _parse_transcript(file_path, cid, meta.get("db_path", ""))
    return _parse_db_only(file_path, cid)


def _parse_transcript(tr_path: str, cid: str, db_path: str) -> list[UsageEvent]:
    raw_rows: list[tuple[int, dict]] = []
    need_db = False
    try:
        with open(tr_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if '"input_tokens"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if "input_tokens" not in d:
                    continue
                ts_sec = parse_iso_to_ts(d.get("created_at", ""))
                if ts_sec is None:
                    continue
                if not d.get("model") and d.get("type") != "CHECKPOINT":
                    need_db = True
                raw_rows.append((ts_sec, d))
    except OSError:
        return []

    if not raw_rows:
        return []

    step_map: dict[int, str] = {}
    dominant = ""
    if need_db and db_path:
        step_map, dominant = _load_db_model_map(db_path)

    events: list[UsageEvent] = []
    for ts_sec, d in raw_rows:
        model = d.get("model")
        if not model:
            if d.get("type") == "CHECKPOINT":
                model = "Checkpoint / Context Compaction"
            else:
                si = d.get("step_index")
                if si in step_map:
                    model = step_map[si]
                elif dominant:
                    model = dominant
                else:
                    model = "Unknown"
        events.append(
            make_event(
                source="Antigravity",
                file_path=tr_path,
                session_id=cid,
                ts_sec=ts_sec,
                model=normalize_ag_model(str(model)),
                input_tokens=d.get("input_tokens") or 0,
                cache_read_tokens=d.get("cache_read_tokens") or 0,
                cache_write_tokens=d.get("cache_write_tokens") or 0,
                output_tokens=d.get("output_tokens") or 0,
            )
        )
    return events


def _parse_db_only(db_path: str, cid: str) -> list[UsageEvent]:
    events: list[UsageEvent] = []
    conn = None
    try:
        conn = _open_ro_sqlite(db_path)
        step_ts: dict[int, int] = {}
        for sidx, smeta in conn.execute("SELECT idx, metadata FROM steps"):
            ts = decode_step_timestamp(smeta)
            if ts:
                step_ts[sidx] = ts
        fallback_ts = int(os.path.getmtime(db_path))
        for _, data in conn.execute("SELECT idx, data FROM gen_metadata"):
            res = decode_gen_meta(data)
            if not res:
                continue
            step_idxs, md, mr, usage = res
            inp = usage.get(2, 0)
            out = usage.get(3, 0)
            cr = usage.get(5, 0)
            if inp == 0 and out == 0 and cr == 0:
                continue
            ts_sec = next((step_ts[si] for si in step_idxs if si in step_ts), None)
            if ts_sec is None:
                ts_sec = min(step_ts.values()) if step_ts else fallback_ts
            mname = normalize_ag_model(md or mr or "Unknown")
            events.append(
                make_event(
                    source="Antigravity",
                    file_path=db_path,
                    session_id=cid,
                    ts_sec=ts_sec,
                    model=mname,
                    input_tokens=inp,
                    cache_read_tokens=cr,
                    cache_write_tokens=0,
                    output_tokens=out,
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
