# -*- coding: utf-8 -*-
"""基于 SQLite 缓存的毫秒级多维聚合统计与 CSV 导出引擎。"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from .cache_db import get_cache_conn
from .models import TZ_CN
from .pricing import calculate_cost, resolve_model_pricing
from .session_titles import load_session_titles


def _build_where(params: dict[str, Any]) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    args: list[Any] = []
    start_date = (params.get("start_date") or "").strip()
    end_date = (params.get("end_date") or "").strip()
    sources = params.get("sources") or []
    models = params.get("models") or []

    if start_date:
        clauses.append("date_str >= ?")
        args.append(start_date)
    if end_date:
        clauses.append("date_str <= ?")
        args.append(end_date)
    if sources:
        ph = ",".join("?" for _ in sources)
        clauses.append(f"source IN ({ph})")
        args.extend(sources)
    if models:
        ph = ",".join("?" for _ in models)
        clauses.append(f"model IN ({ph})")
        args.extend(models)

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where_sql, args


def _bucket_col(granularity: str) -> str:
    if granularity == "week":
        return "week_str"
    if granularity == "month":
        return "month_str"
    return "date_str"


def _calc_hit_rate(inp: int, cr: int) -> float:
    denom = inp + cr
    return round((cr / denom) * 100.0, 2) if denom > 0 else 0.0


def query_dashboard(params: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    """根据筛选条件计算前端仪表盘所需的全部 KPI、图表和表格数据。"""
    granularity = params.get("granularity") or "day"
    stack_by = params.get("stack_by") or "source"
    bcol = _bucket_col(granularity)
    where_sql, args = _build_where(params)

    conn = get_cache_conn()
    try:
        # 1. 元信息（全库范围，便于筛选器展示全部选项）
        all_sources = [r[0] for r in conn.execute("SELECT DISTINCT source FROM events ORDER BY source")]
        all_models = [r[0] for r in conn.execute("SELECT model FROM events GROUP BY model ORDER BY SUM(total_tokens) DESC")]
        min_date, max_date = conn.execute("SELECT MIN(date_str), MAX(date_str) FROM events").fetchone()
        last_sync_row = conn.execute("SELECT value FROM sync_meta WHERE key='last_sync'").fetchone()
        last_sync = last_sync_row[0] if last_sync_row else ""

        # 2. 软件 × 模型 基础聚合（精确算出全部 KPI、软件汇总、模型汇总与分组表）
        sm_rows = conn.execute(
            f"""
            SELECT source, model, COUNT(*), COUNT(DISTINCT session_id),
                   SUM(input_tokens), SUM(cache_read_tokens), SUM(cache_write_tokens),
                   SUM(output_tokens), SUM(total_tokens)
            FROM events
            {where_sql}
            GROUP BY source, model
            ORDER BY SUM(total_tokens) DESC
            """,
            args,
        ).fetchall()

        # 单独统计整体去重会话数与各软件去重会话数
        total_sessions_row = conn.execute(
            f"SELECT COUNT(DISTINCT source || '::' || session_id) FROM events {where_sql}",
            args,
        ).fetchone()
        total_sessions = int(total_sessions_row[0] or 0) if total_sessions_row else 0

        src_sessions: dict[str, int] = {}
        for s, scnt in conn.execute(
            f"SELECT source, COUNT(DISTINCT session_id) FROM events {where_sql} GROUP BY source",
            args,
        ):
            src_sessions[s] = int(scnt or 0)

        kpi = {
            "total_tokens": 0,
            "input_tokens": 0,
            "cache_read_tokens": 0,
            "cache_write_tokens": 0,
            "output_tokens": 0,
            "calls": 0,
            "sessions": total_sessions,
            "cost_usd": 0.0,
            "cost_display": 0.0,
            "cache_hit_rate": 0.0,
            "unpriced_models": [],
        }
        src_acc: dict[str, dict[str, Any]] = {}
        model_acc: dict[str, dict[str, Any]] = {}
        by_source_model: list[dict[str, Any]] = []
        unpriced_set: set[str] = set()

        for src, mod, calls, sess, inp, cr, cw, out, tot in sm_rows:
            calls_i = int(calls or 0)
            inp_i = int(inp or 0)
            cr_i = int(cr or 0)
            cw_i = int(cw or 0)
            out_i = int(out or 0)
            tot_i = int(tot or 0)
            usd, disp, p_status = calculate_cost(mod, inp_i, cr_i, cw_i, out_i, cfg)
            if p_status == "unpriced":
                unpriced_set.add(mod)

            kpi["total_tokens"] += tot_i
            kpi["input_tokens"] += inp_i
            kpi["cache_read_tokens"] += cr_i
            kpi["cache_write_tokens"] += cw_i
            kpi["output_tokens"] += out_i
            kpi["calls"] += calls_i
            kpi["cost_usd"] += usd
            kpi["cost_display"] += disp

            by_source_model.append({
                "source": src,
                "model": mod,
                "calls": calls_i,
                "sessions": int(sess or 0),
                "input_tokens": inp_i,
                "cache_read_tokens": cr_i,
                "cache_write_tokens": cw_i,
                "output_tokens": out_i,
                "total_tokens": tot_i,
                "cache_hit_rate": _calc_hit_rate(inp_i, cr_i),
                "cost_usd": round(usd, 4),
                "cost_display": round(disp, 4),
                "pricing_status": p_status,
            })

            s_item = src_acc.setdefault(src, {
                "source": src,
                "calls": 0,
                "sessions": src_sessions.get(src, 0),
                "input_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "cost_usd": 0.0,
                "cost_display": 0.0,
                "models": set(),
            })
            s_item["calls"] += calls_i
            s_item["input_tokens"] += inp_i
            s_item["cache_read_tokens"] += cr_i
            s_item["cache_write_tokens"] += cw_i
            s_item["output_tokens"] += out_i
            s_item["total_tokens"] += tot_i
            s_item["cost_usd"] += usd
            s_item["cost_display"] += disp
            s_item["models"].add(mod)

            m_item = model_acc.setdefault(mod, {
                "model": mod,
                "calls": 0,
                "input_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "cost_usd": 0.0,
                "cost_display": 0.0,
                "pricing_status": p_status,
                "sources": set(),
            })
            m_item["calls"] += calls_i
            m_item["input_tokens"] += inp_i
            m_item["cache_read_tokens"] += cr_i
            m_item["cache_write_tokens"] += cw_i
            m_item["output_tokens"] += out_i
            m_item["total_tokens"] += tot_i
            m_item["cost_usd"] += usd
            m_item["cost_display"] += disp
            m_item["sources"].add(src)

        kpi["cache_hit_rate"] = _calc_hit_rate(kpi["input_tokens"], kpi["cache_read_tokens"])
        kpi["cost_usd"] = round(kpi["cost_usd"], 4)
        kpi["cost_display"] = round(kpi["cost_display"], 4)
        kpi["unpriced_models"] = sorted(unpriced_set)

        total_all = kpi["total_tokens"] or 1
        by_source: list[dict[str, Any]] = []
        for s_item in sorted(src_acc.values(), key=lambda x: -x["total_tokens"]):
            by_source.append({
                "source": s_item["source"],
                "calls": s_item["calls"],
                "sessions": s_item["sessions"],
                "model_count": len(s_item["models"]),
                "input_tokens": s_item["input_tokens"],
                "cache_read_tokens": s_item["cache_read_tokens"],
                "cache_write_tokens": s_item["cache_write_tokens"],
                "output_tokens": s_item["output_tokens"],
                "total_tokens": s_item["total_tokens"],
                "share_pct": round((s_item["total_tokens"] / total_all) * 100.0, 2) if kpi["total_tokens"] else 0.0,
                "cache_hit_rate": _calc_hit_rate(s_item["input_tokens"], s_item["cache_read_tokens"]),
                "cost_usd": round(s_item["cost_usd"], 4),
                "cost_display": round(s_item["cost_display"], 4),
            })

        by_model: list[dict[str, Any]] = []
        for m_item in sorted(model_acc.values(), key=lambda x: -x["total_tokens"]):
            by_model.append({
                "model": m_item["model"],
                "sources": sorted(m_item["sources"]),
                "calls": m_item["calls"],
                "input_tokens": m_item["input_tokens"],
                "cache_read_tokens": m_item["cache_read_tokens"],
                "cache_write_tokens": m_item["cache_write_tokens"],
                "output_tokens": m_item["output_tokens"],
                "total_tokens": m_item["total_tokens"],
                "share_pct": round((m_item["total_tokens"] / total_all) * 100.0, 2) if kpi["total_tokens"] else 0.0,
                "cache_hit_rate": _calc_hit_rate(m_item["input_tokens"], m_item["cache_read_tokens"]),
                "cost_usd": round(m_item["cost_usd"], 4),
                "cost_display": round(m_item["cost_display"], 4),
                "pricing_status": m_item["pricing_status"],
            })

        # 3. 趋势序列（按 day/week/month 分桶，按 source 或 model 堆叠）
        dim_col = "model" if stack_by == "model" else "source"
        top_models_for_stack: set[str] = set()
        if stack_by == "model":
            top_models_for_stack = {m["model"] for m in by_model[:7]}

        t_rows = conn.execute(
            f"""
            SELECT {bcol}, {dim_col}, model,
                   SUM(input_tokens), SUM(cache_read_tokens), SUM(cache_write_tokens),
                   SUM(output_tokens), SUM(total_tokens)
            FROM events
            {where_sql}
            GROUP BY {bcol}, {dim_col}, model
            ORDER BY {bcol} ASC
            """,
            args,
        ).fetchall()

        buckets_set: set[str] = set()
        series_tok: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        series_cost: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for bval, dim_val, mod, inp, cr, cw, out, tot in t_rows:
            buckets_set.add(bval)
            series_name = dim_val
            if stack_by == "model" and dim_val not in top_models_for_stack:
                series_name = "其他模型"
            series_tok[series_name][bval] += int(tot or 0)
            _, disp, _ = calculate_cost(mod, int(inp or 0), int(cr or 0), int(cw or 0), int(out or 0), cfg)
            series_cost[series_name][bval] += disp

        buckets = sorted(buckets_set)
        ordered_series = sorted(
            series_tok.keys(),
            key=lambda s: (s == "其他模型", -sum(series_tok[s].values())),
        )
        trend_series = [
            {
                "name": sname,
                "tokens": [series_tok[sname].get(b, 0) for b in buckets],
                "costs": [round(series_cost[sname].get(b, 0.0), 4) for b in buckets],
            }
            for sname in ordered_series
        ]

        # 4. 按日期明细（供“按日期明细”表格）
        d_rows = conn.execute(
            f"""
            SELECT date_str, model, COUNT(*), COUNT(DISTINCT session_id),
                   SUM(input_tokens), SUM(cache_read_tokens), SUM(cache_write_tokens),
                   SUM(output_tokens), SUM(total_tokens)
            FROM events
            {where_sql}
            GROUP BY date_str, model
            ORDER BY date_str DESC
            """,
            args,
        ).fetchall()
        date_acc: dict[str, dict[str, Any]] = {}
        for dstr, mod, calls, _sess, inp, cr, cw, out, tot in d_rows:
            inp_i = int(inp or 0)
            cr_i = int(cr or 0)
            cw_i = int(cw or 0)
            out_i = int(out or 0)
            tot_i = int(tot or 0)
            _, disp, _ = calculate_cost(mod, inp_i, cr_i, cw_i, out_i, cfg)
            item = date_acc.setdefault(dstr, {
                "date": dstr,
                "calls": 0,
                "input_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "cost_display": 0.0,
            })
            item["calls"] += int(calls or 0)
            item["input_tokens"] += inp_i
            item["cache_read_tokens"] += cr_i
            item["cache_write_tokens"] += cw_i
            item["output_tokens"] += out_i
            item["total_tokens"] += tot_i
            item["cost_display"] += disp

        # 补上每日真实去重会话数
        for dstr, scnt in conn.execute(
            f"SELECT date_str, COUNT(DISTINCT source || '::' || session_id) FROM events {where_sql} GROUP BY date_str",
            args,
        ):
            if dstr in date_acc:
                date_acc[dstr]["sessions"] = int(scnt or 0)

        by_date = []
        for dstr in sorted(date_acc.keys(), reverse=True):
            it = date_acc[dstr]
            it["sessions"] = it.get("sessions", 0)
            it["cache_hit_rate"] = _calc_hit_rate(it["input_tokens"], it["cache_read_tokens"])
            it["cost_display"] = round(it["cost_display"], 4)
            by_date.append(it)

        # 5. 会话明细（单次 SQL 按软件×会话×模型聚合，默认按费用降序，最多返回 1000 条）
        sess_model_rows = conn.execute(
            f"""
            SELECT source, session_id, model, MIN(date_str), MAX(date_str), MAX(ts_sec),
                   COUNT(*), SUM(input_tokens), SUM(cache_read_tokens),
                   SUM(cache_write_tokens), SUM(output_tokens), SUM(total_tokens)
            FROM events
            {where_sql}
            GROUP BY source, session_id, model
            """,
            args,
        ).fetchall()

        sess_acc: dict[tuple[str, str], dict[str, Any]] = {}
        for src, sid, mod, dmin, dmax, ts_max, calls, inp, cr, cw, out, tot in sess_model_rows:
            inp_i = int(inp or 0)
            cr_i = int(cr or 0)
            cw_i = int(cw or 0)
            out_i = int(out or 0)
            tot_i = int(tot or 0)
            ts_i = int(ts_max or 0)
            _, d_cost, _ = calculate_cost(mod, inp_i, cr_i, cw_i, out_i, cfg)
            key = (src, sid)
            item = sess_acc.get(key)
            if item is None:
                item = {
                    "source": src,
                    "session_id": sid,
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
                sess_acc[key] = item
            if dmin < item["date_min"]:
                item["date_min"] = dmin
            if dmax > item["date_max"]:
                item["date_max"] = dmax
            if ts_i > item["last_ts"]:
                item["last_ts"] = ts_i
            item["calls"] += int(calls or 0)
            item["input_tokens"] += inp_i
            item["cache_read_tokens"] += cr_i
            item["output_tokens"] += out_i
            item["total_tokens"] += tot_i
            item["cost_display"] += d_cost
            item["model_tokens"][mod] = item["model_tokens"].get(mod, 0) + tot_i

        titles_map = load_session_titles(cfg)
        top_sessions: list[dict[str, Any]] = []
        for item in sorted(sess_acc.values(), key=lambda x: (-x["cost_display"], -x["total_tokens"]))[:1000]:
            primary_model = max(item["model_tokens"].items(), key=lambda kv: kv[1])[0] if item["model_tokens"] else "Unknown"
            dmin = item["date_min"]
            dmax = item["date_max"]
            last_ts = item["last_ts"]
            last_time_str = (
                datetime.fromtimestamp(last_ts, tz=timezone.utc).astimezone(TZ_CN).strftime("%Y-%m-%d %H:%M")
                if last_ts > 0
                else ""
            )
            t_info = titles_map.get((item["source"], item["session_id"])) or {}
            title = t_info.get("title") or f"会话 {item['session_id'][:8]}"
            top_sessions.append({
                "source": item["source"],
                "session_id": item["session_id"],
                "title": title,
                "is_subagent": bool(t_info.get("is_subagent", False)),
                "can_inspect": item["source"] in ("Antigravity", "WorkBuddy", "CodeBuddy"),
                "date_range": dmin if dmin == dmax else f"{dmin} ~ {dmax}",
                "last_ts": last_ts,
                "last_time_str": last_time_str,
                "primary_model": primary_model,
                "model_count": len(item["model_tokens"]),
                "calls": item["calls"],
                "input_tokens": item["input_tokens"],
                "cache_read_tokens": item["cache_read_tokens"],
                "output_tokens": item["output_tokens"],
                "total_tokens": item["total_tokens"],
                "cost_display": round(item["cost_display"], 4),
            })

        # 6. 全年热力图数据（基于选定结束日期所在年份，忽略日期截取，但保留软件/模型筛选）
        end_date_str = (params.get("end_date") or max_date or "2026-12-31").strip()
        heat_year = end_date_str[:4] if len(end_date_str) >= 4 else "2026"
        h_params = dict(params)
        h_params["start_date"] = f"{heat_year}-01-01"
        h_params["end_date"] = f"{heat_year}-12-31"
        h_where, h_args = _build_where(h_params)
        heat_rows = conn.execute(
            f"SELECT date_str, SUM(total_tokens) FROM events {h_where} GROUP BY date_str ORDER BY date_str",
            h_args,
        ).fetchall()
        heatmap = [[r[0], int(r[1] or 0)] for r in heat_rows]

        return {
            "kpi": kpi,
            "trend": {
                "granularity": granularity,
                "stack_by": stack_by,
                "buckets": buckets,
                "series": trend_series,
            },
            "by_source": by_source,
            "by_model": by_model,
            "by_source_model": by_source_model,
            "by_date": by_date,
            "top_sessions": top_sessions,
            "heatmap": {"year": heat_year, "data": heatmap},
            "meta": {
                "all_sources": all_sources,
                "all_models": all_models,
                "min_date": min_date or "",
                "max_date": max_date or "",
                "last_sync": last_sync,
                "currency": cfg.get("currency", "CNY"),
                "exchange_rate": float(cfg.get("exchange_rate") or 7.25),
            },
        }
    finally:
        conn.close()


def get_all_models_with_pricing(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """返回缓存中出现过的全部模型及当前生效的定价信息。"""
    conn = get_cache_conn()
    try:
        rows = conn.execute(
            "SELECT model, SUM(total_tokens) FROM events GROUP BY model ORDER BY SUM(total_tokens) DESC"
        ).fetchall()
    finally:
        conn.close()

    custom_pricing = cfg.get("custom_pricing") or {}
    seen: set[str] = set()
    result: list[dict[str, Any]] = []

    for mod, tot in rows:
        seen.add(mod)
        price, status = resolve_model_pricing(mod, custom_pricing)
        result.append({
            "model": mod,
            "total_tokens": int(tot or 0),
            "status": status,
            "input": price["input"] if price else None,
            "cache_read": price["cache_read"] if price else None,
            "cache_write": price["cache_write"] if price else None,
            "output": price["output"] if price else None,
        })

    # 把仅在自定义定价中新增但尚未出现在日志里的模型也包含进来
    for mod, price in custom_pricing.items():
        if mod not in seen and isinstance(price, dict):
            result.append({
                "model": mod,
                "total_tokens": 0,
                "status": "custom",
                "input": float(price.get("input", 0.0)),
                "cache_read": float(price.get("cache_read", 0.0)),
                "cache_write": float(price.get("cache_write", 0.0)),
                "output": float(price.get("output", 0.0)),
            })
    return result


def build_csv_export(params: dict[str, Any], table_type: str, cfg: dict[str, Any]) -> str:
    """生成带 UTF-8 BOM 的 CSV 字符串，兼容 Excel 直接打开中文。"""
    data = query_dashboard(params, cfg)
    currency = cfg.get("currency", "CNY")
    buf = io.StringIO()
    writer = csv.writer(buf)

    if table_type == "source":
        writer.writerow(["软件", "调用次数", "会话数", "模型数", "新增输入", "缓存读取", "缓存写入", "输出", "总Token", "缓存命中率(%)", "占比(%)", f"估算费用({currency})"])
        for r in data["by_source"]:
            writer.writerow([r["source"], r["calls"], r["sessions"], r["model_count"], r["input_tokens"], r["cache_read_tokens"], r["cache_write_tokens"], r["output_tokens"], r["total_tokens"], r["cache_hit_rate"], r["share_pct"], r["cost_display"]])
    elif table_type == "date":
        writer.writerow(["日期", "调用次数", "会话数", "新增输入", "缓存读取", "缓存写入", "输出", "总Token", "缓存命中率(%)", f"估算费用({currency})"])
        for r in data["by_date"]:
            writer.writerow([r["date"], r["calls"], r["sessions"], r["input_tokens"], r["cache_read_tokens"], r["cache_write_tokens"], r["output_tokens"], r["total_tokens"], r["cache_hit_rate"], r["cost_display"]])
    elif table_type == "session":
        writer.writerow(["软件", "会话标题", "会话ID", "日期范围", "主模型", "调用次数", "新增输入", "缓存读取", "输出", "总Token", f"估算费用({currency})"])
        for r in data["top_sessions"]:
            writer.writerow([r["source"], r.get("title", ""), r["session_id"], r["date_range"], r["primary_model"], r["calls"], r["input_tokens"], r["cache_read_tokens"], r["output_tokens"], r["total_tokens"], r["cost_display"]])
    else:
        writer.writerow(["软件", "模型", "调用次数", "会话数", "新增输入", "缓存读取", "缓存写入", "输出", "总Token", "缓存命中率(%)", f"估算费用({currency})", "定价来源"])
        for r in data["by_source_model"]:
            writer.writerow([r["source"], r["model"], r["calls"], r["sessions"], r["input_tokens"], r["cache_read_tokens"], r["cache_write_tokens"], r["output_tokens"], r["total_tokens"], r["cache_hit_rate"], r["cost_display"], r["pricing_status"]])

    return "\ufeff" + buf.getvalue()
