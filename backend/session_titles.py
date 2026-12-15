# -*- coding: utf-8 -*-
"""读取本机各 AI 工具元数据数据库，提供会话标题与子代理关联信息。"""

from __future__ import annotations

import os
import sqlite3
from typing import Any

from .parsers import DEFAULT_SOURCES


def _open_ro_sqlite(db_path: str) -> sqlite3.Connection | None:
    """安全只读打开外部 SQLite 库，防止锁竞争。"""
    if not db_path or not os.path.exists(db_path):
        return None
    try:
        return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
    except Exception:
        return None


def _candidate_paths(source: str, rel_or_file: str, cfg: dict[str, Any]) -> list[str]:
    """合并默认目录与用户自定义目录下的目标数据库路径。"""
    base_dirs = list(DEFAULT_SOURCES.get(source, {}).get("dirs", []))
    custom_dirs = (cfg.get("custom_dirs") or {}).get(source) or []
    paths: list[str] = []
    for d in base_dirs + list(custom_dirs):
        if not d:
            continue
        if d.lower().endswith(".db") or d.lower().endswith(".sqlite"):
            paths.append(d)
        else:
            paths.append(os.path.join(d, rel_or_file))
    return paths


def load_session_titles(cfg: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    """
    批量加载各工具会话标题映射：
    返回 {(source, session_id): {"title": str, "is_subagent": bool, "parent_id": str}}。
    """
    result: dict[tuple[str, str], dict[str, Any]] = {}

    # 1. Antigravity: conversation_summaries.db
    for dbp in _candidate_paths("Antigravity", "conversation_summaries.db", cfg):
        conn = _open_ro_sqlite(dbp)
        if not conn:
            continue
        try:
            raw_ag: dict[str, tuple[str, str]] = {}
            rows = conn.execute(
                "SELECT conversation_id, COALESCE(title, ''), COALESCE(parent_conversation_id, '') "
                "FROM conversation_summaries"
            ).fetchall()
            for cid, title, pid in rows:
                if cid and (cid not in raw_ag or (title and not raw_ag[cid][0])):
                    raw_ag[cid] = (str(title).strip(), str(pid).strip())
            for cid, (title, pid) in raw_ag.items():
                is_sub = bool(pid)
                final_title = title
                if not final_title and is_sub:
                    parent_title = raw_ag.get(pid, ("", ""))[0]
                    if parent_title:
                        final_title = f"子代理 · {parent_title}"
                    else:
                        final_title = f"子代理 ({cid[:8]})"
                result[("Antigravity", cid)] = {
                    "title": final_title,
                    "is_subagent": is_sub,
                    "parent_id": pid,
                }
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    # 2. WorkBuddy: workbuddy.db -> sessions
    for dbp in _candidate_paths("WorkBuddy", "workbuddy.db", cfg):
        conn = _open_ro_sqlite(dbp)
        if not conn:
            continue
        try:
            rows = conn.execute(
                "SELECT id, COALESCE(NULLIF(custom_title, ''), title, '') FROM sessions"
            ).fetchall()
            for sid, title in rows:
                if sid and title:
                    result[("WorkBuddy", str(sid))] = {
                        "title": str(title).strip(),
                        "is_subagent": False,
                        "parent_id": "",
                    }
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    # 3. CodeBuddy: codebuddy.db -> conversations
    for dbp in _candidate_paths("CodeBuddy", "codebuddy.db", cfg):
        conn = _open_ro_sqlite(dbp)
        if not conn:
            continue
        try:
            rows = conn.execute(
                "SELECT id, COALESCE(runtime_session_id, ''), "
                "COALESCE(NULLIF(custom_title, ''), title, '') FROM conversations"
            ).fetchall()
            for cid, rsid, title in rows:
                clean = str(title or "").strip()
                if not clean:
                    continue
                if cid:
                    result[("CodeBuddy", str(cid))] = {
                        "title": clean,
                        "is_subagent": False,
                        "parent_id": "",
                    }
                if rsid:
                    result[("CodeBuddy", str(rsid))] = {
                        "title": clean,
                        "is_subagent": False,
                        "parent_id": "",
                    }
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    # 4. OpenCode: opencode.db -> session
    for dbp in _candidate_paths("OpenCode", "opencode.db", cfg):
        conn = _open_ro_sqlite(dbp)
        if not conn:
            continue
        try:
            rows = conn.execute("SELECT id, COALESCE(title, '') FROM session").fetchall()
            for sid, title in rows:
                if sid and title:
                    result[("OpenCode", str(sid))] = {
                        "title": str(title).strip(),
                        "is_subagent": False,
                        "parent_id": "",
                    }
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    return result
