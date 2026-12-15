# -*- coding: utf-8 -*-
"""单会话问答级（按每次用户提问拆分模型与 Token/费用）明细解析器。"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from typing import Any

from .cache_db import get_cache_conn
from .models import TZ_CN, parse_iso_to_ts
from .parsers.antigravity import _load_db_model_map, normalize_ag_model
from .pricing import calculate_cost
from .session_titles import load_session_titles, resolve_root_session_id

_RE_USER_REQUEST = re.compile(r"<USER_REQUEST>\s*([\s\S]*?)\s*</USER_REQUEST>")
_RE_USER_QUERY = re.compile(r"<user_query>\s*([\s\S]*?)\s*</user_query>")
_RE_SYS_REMINDER = re.compile(r"<system-reminder\b[^>]*>[\s\S]*?</system-reminder>", re.IGNORECASE)
_RE_META_BLOCK = re.compile(
    r"<(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE)\b[^>]*>[\s\S]*?</(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE)>",
    re.IGNORECASE,
)


def _fmt_ts(ts_sec: int | None) -> tuple[str, str]:
    """将 UTC 秒时间戳转换为北京时间 (YYYY-MM-DD HH:MM:SS, YYYY-MM-DD)。"""
    if not ts_sec:
        return "--", ""
    dt = datetime.fromtimestamp(int(ts_sec), tz=timezone.utc).astimezone(TZ_CN)
    return dt.strftime("%Y-%m-%d %H:%M:%S"), dt.strftime("%Y-%m-%d")


def _clean_preview(text: str, limit: int = 160) -> str:
    """生成单行预览文案。"""
    one_line = " ".join(text.split())
    if len(one_line) <= limit:
        return one_line
    return one_line[:limit] + "..."


def _extract_ag_prompt(d: dict[str, Any]) -> str | None:
    """从 Antigravity USER_INPUT 事件中提取干净的用户提问文本；纯系统消息返回 None。"""
    content = str(d.get("content") or "")
    m = _RE_USER_REQUEST.search(content)
    if m:
        txt = m.group(1).strip()
        return txt if txt else None
    if d.get("source") != "USER_EXPLICIT":
        return None
    cleaned = _RE_META_BLOCK.sub("", content).strip()
    return cleaned if cleaned else None


def _extract_buddy_prompt(d: dict[str, Any]) -> str | None:
    """从 WorkBuddy / CodeBuddy user 消息中提取清洗后的用户提问。"""
    content = d.get("content")
    texts: list[str] = []
    if isinstance(content, str):
        texts.append(content)
    elif isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("text"):
                texts.append(str(item["text"]))
            elif isinstance(item, str):
                texts.append(item)
    if not texts:
        return None
    joined = "\n".join(texts)
    cleaned = _RE_SYS_REMINDER.sub("", joined).strip()
    m = _RE_USER_QUERY.search(cleaned)
    if m:
        cleaned = m.group(1).strip()
    return cleaned if cleaned else None


class _TurnAccumulator:
    """单个提问回合（Turn）及其模型与步骤明细累加器。"""

    def __init__(self, index: int, time_str: str, date_str: str, prompt: str, is_system: bool = False) -> None:
        self.index = index
        self.time_str = time_str
        self.date_str = date_str
        self.prompt = prompt
        self.is_system = is_system
        self.calls = 0
        self.input_tokens = 0
        self.cache_read_tokens = 0
        self.cache_write_tokens = 0
        self.output_tokens = 0
        self.total_tokens = 0
        self.cost_display = 0.0
        self.models: dict[str, dict[str, Any]] = {}
        self.steps: list[dict[str, Any]] = []

    def add_step(
        self,
        *,
        time_str: str,
        model: str,
        step_type: str,
        inp: int,
        cr: int,
        cw: int,
        out: int,
        tot: int,
        cfg: dict[str, Any],
    ) -> None:
        _, disp_cost, _ = calculate_cost(model, inp, cr, cw, out, cfg)
        self.calls += 1
        self.input_tokens += inp
        self.cache_read_tokens += cr
        self.cache_write_tokens += cw
        self.output_tokens += out
        self.total_tokens += tot
        self.cost_display += disp_cost

        m_item = self.models.get(model)
        if m_item is None:
            m_item = {
                "model": model,
                "calls": 0,
                "input_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "cost_display": 0.0,
            }
            self.models[model] = m_item
        m_item["calls"] += 1
        m_item["input_tokens"] += inp
        m_item["cache_read_tokens"] += cr
        m_item["cache_write_tokens"] += cw
        m_item["output_tokens"] += out
        m_item["total_tokens"] += tot
        m_item["cost_display"] += disp_cost

        self.steps.append({
            "time_str": time_str,
            "model": model,
            "step_type": step_type,
            "input_tokens": inp,
            "cache_read_tokens": cr,
            "cache_write_tokens": cw,
            "output_tokens": out,
            "total_tokens": tot,
            "cost_display": round(disp_cost, 4),
        })

    def to_dict(self, start_date: str = "", end_date: str = "") -> dict[str, Any]:
        in_range = True
        if start_date and self.date_str and self.date_str < start_date:
            in_range = False
        if end_date and self.date_str and self.date_str > end_date:
            in_range = False
        model_list = sorted(self.models.values(), key=lambda x: -x["total_tokens"])
        for m in model_list:
            m["cost_display"] = round(m["cost_display"], 4)
        return {
            "index": self.index,
            "time_str": self.time_str,
            "date_str": self.date_str,
            "in_range": in_range,
            "is_system": self.is_system,
            "prompt": self.prompt,
            "prompt_preview": _clean_preview(self.prompt),
            "calls": self.calls,
            "input_tokens": self.input_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "cost_display": round(self.cost_display, 4),
            "models": model_list,
            "steps": self.steps,
        }


def _parse_antigravity_turns(
    tr_path: str, cid: str, cfg: dict[str, Any]
) -> tuple[list[_TurnAccumulator], str]:
    """解析 Antigravity transcript.jsonl 的提问与逐步模型消耗。"""
    raw_lines: list[dict[str, Any]] = []
    need_db = False
    try:
        with open(tr_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("type") == "USER_INPUT" or "input_tokens" in d:
                    if "input_tokens" in d and not d.get("model") and d.get("type") != "CHECKPOINT":
                        need_db = True
                    raw_lines.append(d)
    except OSError:
        return [], "无法读取该会话日志文件。"

    step_map: dict[int, str] = {}
    dominant = ""
    if need_db:
        # 从同级目录定位 conversations/<cid>.db
        # tr_path: .../<base>/brain/<cid>/.system_generated/logs/transcript.jsonl
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(tr_path)))))
        db_path = os.path.join(base_dir, "conversations", f"{cid}.db")
        step_map, dominant = _load_db_model_map(db_path)

    turns: list[_TurnAccumulator] = []
    current_turn: _TurnAccumulator | None = None
    q_idx = 0

    for d in raw_lines:
        ts_sec = parse_iso_to_ts(d.get("created_at", ""))
        time_str, date_str = _fmt_ts(ts_sec)

        if d.get("type") == "USER_INPUT":
            prompt = _extract_ag_prompt(d)
            if prompt:
                q_idx += 1
                current_turn = _TurnAccumulator(q_idx, time_str, date_str, prompt)
                turns.append(current_turn)
            continue

        if "input_tokens" not in d:
            continue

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
        model = normalize_ag_model(str(model))

        inp = max(0, int(d.get("input_tokens") or 0))
        cr = max(0, int(d.get("cache_read_tokens") or 0))
        cw = max(0, int(d.get("cache_write_tokens") or 0))
        out = max(0, int(d.get("output_tokens") or 0))
        tot = inp + cr + cw + out

        if current_turn is None:
            current_turn = _TurnAccumulator(0, time_str, date_str, "（初始系统上下文 / 唤醒步骤）", is_system=True)
            turns.append(current_turn)

        current_turn.add_step(
            time_str=time_str,
            model=model,
            step_type=str(d.get("type") or "MODEL"),
            inp=inp,
            cr=cr,
            cw=cw,
            out=out,
            tot=tot,
            cfg=cfg,
        )

    return turns, ""


def _parse_buddy_turns(file_path: str, cfg: dict[str, Any]) -> tuple[list[_TurnAccumulator], str]:
    """解析 WorkBuddy / CodeBuddy JSONL 会话的逐问模型与 Token 消耗。"""
    turns: list[_TurnAccumulator] = []
    current_turn: _TurnAccumulator | None = None
    seen_keys: set[tuple] = set()
    q_idx = 0

    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            for line_no, line in enumerate(f):
                try:
                    d = json.loads(line)
                except Exception:
                    continue

                ts = d.get("timestamp")
                ts_sec = (int(ts / 1000.0) if ts > 1e12 else int(ts)) if isinstance(ts, (int, float)) else None
                time_str, date_str = _fmt_ts(ts_sec)

                # 用户提问行
                if d.get("type") == "message" and d.get("role") == "user":
                    prompt = _extract_buddy_prompt(d)
                    if prompt:
                        q_idx += 1
                        current_turn = _TurnAccumulator(q_idx, time_str, date_str, prompt)
                        turns.append(current_turn)
                    continue

                # 用量统计行（与 parsers/workbuddy.py 完全一致的去重与口径）
                pd = d.get("providerData") or {}
                ru = pd.get("rawUsage") or d.get("usage")
                if not isinstance(ru, dict) or not ru:
                    continue

                req_id = pd.get("conversationRequestId")
                msg_id = pd.get("messageId")
                step_seq = pd.get("stepSeq")
                dedup_key = (req_id, msg_id, step_seq) if (req_id is not None or msg_id is not None) else ("line", line_no)
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)

                model = str(pd.get("model") or pd.get("requestModelId") or "Unknown").strip() or "Unknown"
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
                    inp_uncached = int(p_miss) if p_miss is not None else max(0, int(pt) - cache_read - cache_write)
                    out_tok = int(ct) if ct is not None else int(ot or 0)
                    tot_tok = int(tt) if tt is not None else (inp_uncached + cache_read + cache_write + out_tok)
                else:
                    inp_uncached = int(it or 0)
                    out_tok = int(ot or 0)
                    tot_tok = int(tt) if tt is not None else (inp_uncached + cache_read + cache_write + out_tok)

                if current_turn is None:
                    current_turn = _TurnAccumulator(0, time_str, date_str, "（初始系统上下文）", is_system=True)
                    turns.append(current_turn)

                current_turn.add_step(
                    time_str=time_str,
                    model=model,
                    step_type=str(d.get("type") or "step"),
                    inp=max(0, inp_uncached),
                    cr=max(0, cache_read),
                    cw=max(0, cache_write),
                    out=max(0, out_tok),
                    tot=max(0, tot_tok),
                    cfg=cfg,
                )
    except OSError:
        return [], "无法读取该会话日志文件。"

    return turns, ""


def get_session_detail(
    source: str,
    session_id: str,
    cfg: dict[str, Any],
    start_date: str = "",
    end_date: str = "",
) -> dict[str, Any]:
    """获取单个会话的标题、模型汇总以及逐个问题的模型和 Token 消耗明细。"""
    titles = load_session_titles(cfg)
    t_info = titles.get((source, session_id)) or {}
    title = t_info.get("title") or f"会话 {session_id[:8]}"
    group_name = t_info.get("group") or ""
    is_subagent = bool(t_info.get("is_subagent", False))
    agent_name = str(t_info.get("agent_name") or "")

    parent_session_id = ""
    parent_title = ""
    if is_subagent:
        root_sid = str(t_info.get("root_session_id") or "")
        if root_sid and root_sid != session_id:
            parent_session_id = root_sid
            p_info = titles.get((source, root_sid)) or {}
            parent_title = p_info.get("title") or f"会话 {root_sid[:8]}"

    child_ids: list[str] = []
    if not is_subagent:
        child_ids = [
            cid
            for (s, cid), _info in titles.items()
            if s == source and cid != session_id and resolve_root_session_id(s, cid, titles) == session_id
        ]

    conn = get_cache_conn()
    try:
        file_row = conn.execute(
            "SELECT DISTINCT file_path FROM events WHERE source = ? AND session_id = ? LIMIT 1",
            (source, session_id),
        ).fetchone()
        file_path = file_row[0] if file_row else ""

        mod_rows = conn.execute(
            """
            SELECT model, COUNT(*), SUM(input_tokens), SUM(cache_read_tokens),
                   SUM(cache_write_tokens), SUM(output_tokens), SUM(total_tokens)
            FROM events
            WHERE source = ? AND session_id = ?
            GROUP BY model
            ORDER BY SUM(total_tokens) DESC
            """,
            (source, session_id),
        ).fetchall()

        sub_rows: list[Any] = []
        if child_ids:
            ph = ",".join("?" for _ in child_ids)
            sub_rows = conn.execute(
                f"""
                SELECT session_id, model, MIN(date_str), MAX(date_str), MAX(ts_sec),
                       COUNT(*), SUM(input_tokens), SUM(cache_read_tokens),
                       SUM(cache_write_tokens), SUM(output_tokens), SUM(total_tokens)
                FROM events
                WHERE source = ? AND session_id IN ({ph})
                GROUP BY session_id, model
                """,
                [source, *child_ids],
            ).fetchall()
    finally:
        conn.close()

    by_model_cache: list[dict[str, Any]] = []
    for mod, calls, inp, cr, cw, out, tot in mod_rows:
        inp_i = int(inp or 0)
        cr_i = int(cr or 0)
        cw_i = int(cw or 0)
        out_i = int(out or 0)
        tot_i = int(tot or 0)
        _, disp_cost, _ = calculate_cost(mod, inp_i, cr_i, cw_i, out_i, cfg)
        by_model_cache.append({
            "model": mod,
            "calls": int(calls or 0),
            "input_tokens": inp_i,
            "cache_read_tokens": cr_i,
            "cache_write_tokens": cw_i,
            "output_tokens": out_i,
            "total_tokens": tot_i,
            "cost_display": round(disp_cost, 4),
        })

    supported_turns = False
    note = ""
    turns_list: list[_TurnAccumulator] = []

    if source == "Antigravity":
        if file_path and file_path.lower().endswith(".jsonl") and os.path.exists(file_path):
            supported_turns = True
            turns_list, note = _parse_antigravity_turns(file_path, session_id, cfg)
        elif file_path and file_path.lower().endswith(".db"):
            note = "该会话为迁移前二进制格式（无 transcript.jsonl），仅展示模型级汇总。"
        else:
            note = "未找到该会话的原始日志。"
    elif source in ("WorkBuddy", "CodeBuddy"):
        if file_path and os.path.exists(file_path):
            supported_turns = True
            turns_list, note = _parse_buddy_turns(file_path, cfg)
        else:
            note = "未找到该会话的原始日志。"
    else:
        note = f"{source} 当前仅支持按模型级汇总，暂未开放逐问拆分。"

    # 过滤掉 0 调用且 0 Token 的空系统占位，但保留真实提问（即使该提问无调用也保留）
    turns_data = [
        t.to_dict(start_date, end_date)
        for t in turns_list
        if not (t.is_system and t.calls == 0 and t.total_tokens == 0)
    ]

    if supported_turns and turns_data:
        # 用精细解析得到的模型汇总（与 turns 完全一致）
        m_acc: dict[str, dict[str, Any]] = {}
        tot_calls = tot_in = tot_cr = tot_cw = tot_out = tot_all = 0
        tot_cost = 0.0
        for td in turns_data:
            tot_calls += td["calls"]
            tot_in += td["input_tokens"]
            tot_cr += td["cache_read_tokens"]
            tot_cw += td["cache_write_tokens"]
            tot_out += td["output_tokens"]
            tot_all += td["total_tokens"]
            tot_cost += td["cost_display"]
            for m in td["models"]:
                mi = m_acc.setdefault(m["model"], {
                    "model": m["model"],
                    "calls": 0,
                    "input_tokens": 0,
                    "cache_read_tokens": 0,
                    "cache_write_tokens": 0,
                    "output_tokens": 0,
                    "total_tokens": 0,
                    "cost_display": 0.0,
                })
                mi["calls"] += m["calls"]
                mi["input_tokens"] += m["input_tokens"]
                mi["cache_read_tokens"] += m["cache_read_tokens"]
                mi["cache_write_tokens"] += m["cache_write_tokens"]
                mi["output_tokens"] += m["output_tokens"]
                mi["total_tokens"] += m["total_tokens"]
                mi["cost_display"] += m["cost_display"]
        by_model = sorted(m_acc.values(), key=lambda x: -x["total_tokens"])
        for m in by_model:
            m["cost_display"] = round(m["cost_display"], 4)
    else:
        by_model = by_model_cache
        tot_calls = sum(m["calls"] for m in by_model)
        tot_in = sum(m["input_tokens"] for m in by_model)
        tot_cr = sum(m["cache_read_tokens"] for m in by_model)
        tot_cw = sum(m["cache_write_tokens"] for m in by_model)
        tot_out = sum(m["output_tokens"] for m in by_model)
        tot_all = sum(m["total_tokens"] for m in by_model)
        tot_cost = sum(m["cost_display"] for m in by_model)

    own_calls = tot_calls
    own_tokens = tot_all
    own_cost = tot_cost

    # 汇总关联子代理的明细与模型消耗，合并计入主会话总汇总
    sub_acc: dict[str, dict[str, Any]] = {}
    merged_models: dict[str, dict[str, Any]] = {
        m["model"]: dict(m) for m in by_model
    }
    sub_calls = sub_in = sub_cr = sub_cw = sub_out = sub_all = 0
    sub_cost = 0.0

    for sub_sid, mod, dmin, dmax, ts_max, calls, inp, cr, cw, out, tot in sub_rows:
        calls_i = int(calls or 0)
        inp_i = int(inp or 0)
        cr_i = int(cr or 0)
        cw_i = int(cw or 0)
        out_i = int(out or 0)
        tot_i = int(tot or 0)
        ts_i = int(ts_max or 0)
        _, disp_cost, _ = calculate_cost(mod, inp_i, cr_i, cw_i, out_i, cfg)

        sub_calls += calls_i
        sub_in += inp_i
        sub_cr += cr_i
        sub_cw += cw_i
        sub_out += out_i
        sub_all += tot_i
        sub_cost += disp_cost

        mm = merged_models.get(mod)
        if mm is None:
            mm = {
                "model": mod,
                "calls": 0,
                "input_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "cost_display": 0.0,
            }
            merged_models[mod] = mm
        mm["calls"] += calls_i
        mm["input_tokens"] += inp_i
        mm["cache_read_tokens"] += cr_i
        mm["cache_write_tokens"] += cw_i
        mm["output_tokens"] += out_i
        mm["total_tokens"] += tot_i
        mm["cost_display"] += disp_cost

        s_item = sub_acc.get(sub_sid)
        if s_item is None:
            s_item = {
                "session_id": sub_sid,
                "date_min": dmin,
                "date_max": dmax,
                "last_ts": ts_i,
                "calls": 0,
                "input_tokens": 0,
                "cache_read_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "cost_display": 0.0,
                "model_tokens": {},
            }
            sub_acc[sub_sid] = s_item
        if dmin < s_item["date_min"]:
            s_item["date_min"] = dmin
        if dmax > s_item["date_max"]:
            s_item["date_max"] = dmax
        if ts_i > s_item["last_ts"]:
            s_item["last_ts"] = ts_i
        s_item["calls"] += calls_i
        s_item["input_tokens"] += inp_i
        s_item["cache_read_tokens"] += cr_i
        s_item["output_tokens"] += out_i
        s_item["total_tokens"] += tot_i
        s_item["cost_display"] += disp_cost
        s_item["model_tokens"][mod] = s_item["model_tokens"].get(mod, 0) + tot_i

    subagents: list[dict[str, Any]] = []
    for s_raw in sorted(sub_acc.values(), key=lambda x: (-x["cost_display"], -x["total_tokens"])):
        st_info = titles.get((source, s_raw["session_id"])) or {}
        s_agent = str(st_info.get("agent_name") or "")
        s_title = st_info.get("title") or (f"子代理 · {s_agent}" if s_agent else f"子代理 ({s_raw['session_id'][:8]})")
        s_primary = max(s_raw["model_tokens"].items(), key=lambda kv: kv[1])[0] if s_raw["model_tokens"] else "Unknown"
        s_last_str, _ = _fmt_ts(s_raw["last_ts"])
        s_dmin = s_raw["date_min"]
        s_dmax = s_raw["date_max"]
        subagents.append({
            "source": source,
            "session_id": s_raw["session_id"],
            "agent_name": s_agent,
            "title": s_title,
            "date_range": s_dmin if s_dmin == s_dmax else f"{s_dmin} ~ {s_dmax}",
            "last_time_str": s_last_str,
            "primary_model": s_primary,
            "model_count": len(s_raw["model_tokens"]),
            "calls": s_raw["calls"],
            "input_tokens": s_raw["input_tokens"],
            "cache_read_tokens": s_raw["cache_read_tokens"],
            "output_tokens": s_raw["output_tokens"],
            "total_tokens": s_raw["total_tokens"],
            "cost_display": round(s_raw["cost_display"], 4),
            "can_inspect": source in ("Antigravity", "WorkBuddy", "CodeBuddy"),
        })

    if subagents:
        by_model = sorted(merged_models.values(), key=lambda x: -x["total_tokens"])
        for m in by_model:
            m["cost_display"] = round(m["cost_display"], 4)
        tot_calls += sub_calls
        tot_in += sub_in
        tot_cr += sub_cr
        tot_cw += sub_cw
        tot_out += sub_out
        tot_all += sub_all
        tot_cost += sub_cost

    question_count = sum(1 for t in turns_data if not t["is_system"])
    denom = tot_in + tot_cr
    hit_rate = round((tot_cr / denom) * 100.0, 2) if denom > 0 else 0.0

    return {
        "source": source,
        "session_id": session_id,
        "title": title,
        "group": group_name,
        "is_subagent": is_subagent,
        "agent_name": agent_name,
        "parent_session_id": parent_session_id,
        "parent_title": parent_title,
        "subagents": subagents,
        "supported_turns": supported_turns,
        "note": note,
        "summary": {
            "questions": question_count,
            "calls": tot_calls,
            "input_tokens": tot_in,
            "cache_read_tokens": tot_cr,
            "cache_write_tokens": tot_cw,
            "output_tokens": tot_out,
            "total_tokens": tot_all,
            "cache_hit_rate": hit_rate,
            "cost_display": round(tot_cost, 4),
            "currency": cfg.get("currency", "CNY"),
            "subagent_count": len(subagents),
            "subagent_calls": sub_calls,
            "subagent_tokens": sub_all,
            "subagent_cost_display": round(sub_cost, 4),
            "own_calls": own_calls,
            "own_tokens": own_tokens,
            "own_cost_display": round(own_cost, 4),
        },
        "by_model": by_model,
        "turns": turns_data,
    }
