# -*- coding: utf-8 -*-
"""统一用量事件数据模型与时间转换辅助函数。"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

# 统一采用北京时间（UTC+8）做日/周/月分桶
TZ_CN = timezone(timedelta(hours=8))


@dataclass(slots=True)
class UsageEvent:
    """标准化后的单次模型调用 Token 用量记录。"""

    source: str
    file_path: str
    session_id: str
    ts_sec: int
    date_str: str
    week_str: str
    month_str: str
    model: str
    input_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    output_tokens: int
    total_tokens: int


def ts_to_buckets(ts_sec: int) -> tuple[str, str, str]:
    """将 UTC 秒时间戳转换为 UTC+8 下的 (YYYY-MM-DD, YYYY-Www, YYYY-MM)。"""
    dt = datetime.fromtimestamp(ts_sec, tz=timezone.utc).astimezone(TZ_CN)
    date_str = dt.strftime("%Y-%m-%d")
    iso_year, iso_week, _ = dt.isocalendar()
    week_str = f"{iso_year}-W{iso_week:02d}"
    month_str = dt.strftime("%Y-%m")
    return date_str, week_str, month_str


def parse_iso_to_ts(iso_str: str) -> int | None:
    """解析 ISO8601 时间字符串为 UTC 秒时间戳。"""
    if not iso_str or not isinstance(iso_str, str):
        return None
    try:
        s = iso_str.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except Exception:
        return None


def make_event(
    *,
    source: str,
    file_path: str,
    session_id: str,
    ts_sec: int,
    model: str,
    input_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    output_tokens: int = 0,
    total_tokens: int | None = None,
) -> UsageEvent:
    """构造标准 UsageEvent，自动计算日期分桶与兜底总 Token。"""
    inp = max(0, int(input_tokens or 0))
    cr = max(0, int(cache_read_tokens or 0))
    cw = max(0, int(cache_write_tokens or 0))
    out = max(0, int(output_tokens or 0))
    tot = int(total_tokens) if total_tokens is not None else (inp + cr + cw + out)
    tot = max(0, tot)
    date_str, week_str, month_str = ts_to_buckets(int(ts_sec))
    return UsageEvent(
        source=source,
        file_path=file_path,
        session_id=session_id or "",
        ts_sec=int(ts_sec),
        date_str=date_str,
        week_str=week_str,
        month_str=month_str,
        model=(model or "Unknown").strip() or "Unknown",
        input_tokens=inp,
        cache_read_tokens=cr,
        cache_write_tokens=cw,
        output_tokens=out,
        total_tokens=tot,
    )
