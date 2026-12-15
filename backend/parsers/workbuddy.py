# -*- coding: utf-8 -*-
"""WorkBuddy 与 CodeBuddy 本地 JSONL 会话日志解析器。"""

from __future__ import annotations

import glob
import os
import json

from ..models import UsageEvent, make_event


def discover_targets(source_name: str, base_dirs: list[str]) -> list[tuple[str, int, int, dict]]:
    """发现 WorkBuddy 或 CodeBuddy 的 projects/**/*.jsonl 文件。"""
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
                targets.append((fp, st.st_mtime_ns, st.st_size, {"source": source_name}))
            except OSError:
                continue
    return targets


def parse_target(file_path: str, meta: dict) -> list[UsageEvent]:
    """
    解析单个 WorkBuddy/CodeBuddy JSONL 文件。
    关键去重：按 (conversationRequestId, messageId, stepSeq) 去重，防止 CodeBuddy 同消息 reasoning/message 双写重复统计。
    """
    source_name = meta.get("source", "WorkBuddy")
    session_id = os.path.splitext(os.path.basename(file_path))[0]
    seen_keys: set[tuple] = set()
    events: list[UsageEvent] = []

    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            for line_no, line in enumerate(f):
                if "rawUsage" not in line and '"usage"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                ts = d.get("timestamp")
                if not isinstance(ts, (int, float)):
                    continue
                ts_sec = int(ts / 1000.0) if ts > 1e12 else int(ts)

                pd = d.get("providerData") or {}
                ru = pd.get("rawUsage") or d.get("usage")
                if not isinstance(ru, dict) or not ru:
                    continue

                req_id = pd.get("conversationRequestId")
                msg_id = pd.get("messageId")
                step_seq = pd.get("stepSeq")
                if req_id is not None or msg_id is not None:
                    dedup_key = (req_id, msg_id, step_seq)
                else:
                    dedup_key = ("line", line_no)
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)

                model = pd.get("model") or pd.get("requestModelId") or "Unknown"

                pt = ru.get("prompt_tokens")
                it = ru.get("input_tokens") if ru.get("input_tokens") is not None else ru.get("inputTokens")
                ct = ru.get("completion_tokens")
                ot = ru.get("output_tokens") if ru.get("output_tokens") is not None else ru.get("outputTokens")
                tt = ru.get("total_tokens") if ru.get("total_tokens") is not None else ru.get("totalTokens")

                p_hit = ru.get("prompt_cache_hit_tokens") or 0
                c_read = ru.get("cache_read_input_tokens") or 0
                ptd_cached = ((ru.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0
                cache_read = max(int(p_hit), int(c_read), int(ptd_cached))

                p_write = ru.get("prompt_cache_write_tokens") or 0
                c_create = ru.get("cache_creation_input_tokens") or 0
                cache_write = max(int(p_write), int(c_create))

                p_miss = ru.get("prompt_cache_miss_tokens")
                if pt is not None:
                    if p_miss is not None:
                        inp_uncached = int(p_miss)
                    else:
                        inp_uncached = max(0, int(pt) - cache_read - cache_write)
                    out_tok = int(ct) if ct is not None else int(ot or 0)
                    tot_tok = int(tt) if tt is not None else (inp_uncached + cache_read + cache_write + out_tok)
                else:
                    inp_uncached = int(it or 0)
                    out_tok = int(ot or 0)
                    tot_tok = int(tt) if tt is not None else (inp_uncached + cache_read + cache_write + out_tok)

                events.append(
                    make_event(
                        source=source_name,
                        file_path=file_path,
                        session_id=session_id,
                        ts_sec=ts_sec,
                        model=str(model),
                        input_tokens=inp_uncached,
                        cache_read_tokens=cache_read,
                        cache_write_tokens=cache_write,
                        output_tokens=out_tok,
                        total_tokens=tot_tok,
                    )
                )
    except OSError:
        return []

    return events
