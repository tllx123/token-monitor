# -*- coding: utf-8 -*-
"""增量 SQLite 缓存库：避免每次打开重复解析数千个日志与 Protobuf 文件。"""

from __future__ import annotations

import os
import sqlite3
import time
from typing import Any

from .parsers import DEFAULT_SOURCES, get_source_targets
from .pricing import CONFIG_DIR

CACHE_DB_PATH = os.path.join(CONFIG_DIR, "cache.sqlite")


def get_cache_conn() -> sqlite3.Connection:
    """获取缓存数据库连接并初始化表结构。"""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    conn = sqlite3.connect(CACHE_DB_PATH, timeout=10.0)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS file_sync (
            source TEXT NOT NULL,
            file_path TEXT PRIMARY KEY,
            mtime_ns INTEGER NOT NULL,
            size INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS events (
            source TEXT NOT NULL,
            file_path TEXT NOT NULL,
            session_id TEXT NOT NULL,
            ts_sec INTEGER NOT NULL,
            date_str TEXT NOT NULL,
            week_str TEXT NOT NULL,
            month_str TEXT NOT NULL,
            model TEXT NOT NULL,
            input_tokens INTEGER NOT NULL,
            cache_read_tokens INTEGER NOT NULL,
            cache_write_tokens INTEGER NOT NULL,
            output_tokens INTEGER NOT NULL,
            total_tokens INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_events_date_src_model
            ON events(date_str, source, model);
        CREATE INDEX IF NOT EXISTS idx_events_file
            ON events(file_path);
        CREATE INDEX IF NOT EXISTS idx_events_src_session
            ON events(source, session_id);
        CREATE TABLE IF NOT EXISTS sync_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )
    return conn


def sync_all(cfg: dict[str, Any], force: bool = False) -> dict[str, Any]:
    """
    增量扫描并同步所有已启用数据源到 cache.sqlite。
    返回同步报告（扫描文件数、更新文件数、删除文件数、耗时毫秒、各数据源状态）。
    """
    t0 = time.perf_counter()
    enabled = set(cfg.get("enabled_sources") or DEFAULT_SOURCES.keys())
    custom_dirs_map: dict[str, list[str]] = cfg.get("custom_dirs") or {}

    conn = get_cache_conn()
    try:
        if force:
            conn.execute("DELETE FROM file_sync")
            conn.execute("DELETE FROM events")
            conn.commit()

        existing_sync: dict[str, tuple[str, int, int]] = {}
        for src, fp, mtime_ns, size in conn.execute("SELECT source, file_path, mtime_ns, size FROM file_sync"):
            existing_sync[fp] = (src, mtime_ns, size)

        discovered_all: dict[str, tuple[str, int, int, dict, Any]] = {}
        source_status: dict[str, dict[str, Any]] = {}

        for source in DEFAULT_SOURCES:
            c_dirs = custom_dirs_map.get(source) or []
            targets, parser_fn = get_source_targets(source, c_dirs)
            is_enabled = source in enabled
            source_status[source] = {
                "enabled": is_enabled,
                "files": len(targets),
                "dirs": list(DEFAULT_SOURCES[source]["dirs"]) + c_dirs,
            }
            if not is_enabled:
                continue
            for fp, mtime_ns, size, meta in targets:
                discovered_all[fp] = (source, mtime_ns, size, meta, parser_fn)

        # 删除已失效、已移除或被禁用的旧文件缓存
        stale_paths = [fp for fp in existing_sync if fp not in discovered_all]
        if stale_paths:
            for i in range(0, len(stale_paths), 400):
                batch = stale_paths[i : i + 400]
                placeholders = ",".join("?" for _ in batch)
                conn.execute(f"DELETE FROM events WHERE file_path IN ({placeholders})", batch)
                conn.execute(f"DELETE FROM file_sync WHERE file_path IN ({placeholders})", batch)

        updated_files = 0
        for fp, (source, mtime_ns, size, meta, parser_fn) in discovered_all.items():
            prev = existing_sync.get(fp)
            if prev is not None and prev[0] == source and prev[1] == mtime_ns and prev[2] == size:
                continue
            events = parser_fn(fp, meta)
            conn.execute("DELETE FROM events WHERE file_path = ?", (fp,))
            if events:
                conn.executemany(
                    """
                    INSERT INTO events (
                        source, file_path, session_id, ts_sec, date_str, week_str, month_str,
                        model, input_tokens, cache_read_tokens, cache_write_tokens, output_tokens, total_tokens
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            e.source,
                            e.file_path,
                            e.session_id,
                            e.ts_sec,
                            e.date_str,
                            e.week_str,
                            e.month_str,
                            e.model,
                            e.input_tokens,
                            e.cache_read_tokens,
                            e.cache_write_tokens,
                            e.output_tokens,
                            e.total_tokens,
                        )
                        for e in events
                    ],
                )
            conn.execute(
                "INSERT OR REPLACE INTO file_sync (source, file_path, mtime_ns, size) VALUES (?, ?, ?, ?)",
                (source, fp, mtime_ns, size),
            )
            updated_files += 1

        now_str = time.strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("INSERT OR REPLACE INTO sync_meta (key, value) VALUES ('last_sync', ?)", (now_str,))
        conn.commit()

        # 补充每个数据源在缓存中的事件计数
        for src, cnt in conn.execute("SELECT source, COUNT(*) FROM events GROUP BY source"):
            if src in source_status:
                source_status[src]["events"] = cnt
        for info in source_status.values():
            info.setdefault("events", 0)

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        return {
            "total_files": len(discovered_all),
            "updated_files": updated_files,
            "removed_files": len(stale_paths),
            "elapsed_ms": elapsed_ms,
            "last_sync": now_str,
            "sources": source_status,
        }
    finally:
        conn.close()
