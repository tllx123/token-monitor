# -*- coding: utf-8 -*-
"""读取本机各 AI 工具元数据数据库，提供会话标题、所属项目/分组与子代理关联信息。"""

from __future__ import annotations

import json
import os
import sqlite3
from typing import Any
from urllib.parse import unquote, urlparse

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


def _extract_dir_name(path_or_uri: str) -> str:
    """从文件路径或 file:// URI 中提取末级目录名称作为分组名。"""
    s = str(path_or_uri or "").strip()
    if not s:
        return ""
    if s.startswith("file://"):
        parsed = urlparse(s)
        s = unquote(parsed.path or "")
        # Windows file:///d%3A/... -> /d:/...
        if len(s) >= 3 and s[0] == "/" and s[2] == ":":
            s = s[1:]
    s = s.replace("\\", "/").rstrip("/")
    if not s:
        return ""
    name = s.split("/")[-1].strip()
    # 忽略纯盘符如 C: 或 D:
    if len(name) == 2 and name[1] == ":":
        return ""
    return name


def resolve_root_session_id(
    source: str, session_id: str, titles_map: dict[tuple[str, str], dict[str, Any]]
) -> str:
    """解析会话所属的最顶层主会话 ID；若本身为主会话或无父链则原样返回。"""
    info = titles_map.get((source, session_id))
    if info:
        root_id = str(info.get("root_session_id") or "").strip()
        if root_id:
            return root_id
    return session_id


def _trace_root_id(cid: str, parent_getter: Any) -> str:
    """沿父会话链向上追溯顶层主会话 ID（带防环保护）。"""
    cur = cid
    visited = {cid}
    while True:
        pid = str(parent_getter(cur) or "").strip()
        if not pid or pid in visited:
            break
        visited.add(pid)
        cur = pid
    return cur


def load_session_titles(cfg: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    """
    批量加载各工具会话标题与项目分组映射：
    返回 {(source, session_id): {"title": str, "group": str, "is_subagent": bool, "parent_id": str, "root_session_id": str, "agent_name": str}}。
    """
    result: dict[tuple[str, str], dict[str, Any]] = {}

    # 1. Antigravity: conversation_summaries.db
    for dbp in _candidate_paths("Antigravity", "conversation_summaries.db", cfg):
        conn = _open_ro_sqlite(dbp)
        if not conn:
            continue
        try:
            raw_ag: dict[str, tuple[str, str, str, str]] = {}
            rows = conn.execute(
                "SELECT conversation_id, COALESCE(title, ''), COALESCE(parent_conversation_id, ''), "
                "COALESCE(workspace_uris, ''), COALESCE(project_id, ''), COALESCE(agent_name, '') "
                "FROM conversation_summaries"
            ).fetchall()
            for cid, title, pid, ws_uris, proj_id, agent_name in rows:
                if not cid:
                    continue
                grp = ""
                if ws_uris and str(proj_id or "") != "outside-of-project":
                    try:
                        uris = json.loads(ws_uris)
                        if isinstance(uris, list) and uris:
                            grp = _extract_dir_name(str(uris[0]))
                    except Exception:
                        grp = _extract_dir_name(str(ws_uris))
                t_clean = str(title).strip()
                p_clean = str(pid).strip()
                a_clean = str(agent_name).strip()
                prev = raw_ag.get(cid)
                if prev is None or (t_clean and not prev[0]) or (grp and not prev[2]) or (a_clean and not prev[3]):
                    raw_ag[cid] = (
                        t_clean or (prev[0] if prev else ""),
                        p_clean or (prev[1] if prev else ""),
                        grp or (prev[2] if prev else ""),
                        a_clean or (prev[3] if prev else ""),
                    )

            for cid, (title, pid, grp, agent_name) in raw_ag.items():
                is_sub = bool(pid)
                root_id = _trace_root_id(cid, lambda k: (raw_ag.get(k) or ("", "", "", ""))[1]) if is_sub else cid
                final_title = title
                final_group = grp
                if is_sub:
                    # 沿父链查找第一个非空分组名
                    if not final_group:
                        cur = pid
                        visited = {cid}
                        while cur and cur not in visited:
                            visited.add(cur)
                            p_info = raw_ag.get(cur)
                            if not p_info:
                                break
                            if p_info[2]:
                                final_group = p_info[2]
                                break
                            cur = p_info[1]
                    if not final_title:
                        if agent_name:
                            final_title = f"子代理 · {agent_name}"
                        else:
                            final_title = f"子代理 ({cid[:8]})"
                result[("Antigravity", cid)] = {
                    "title": final_title,
                    "group": final_group,
                    "is_subagent": is_sub,
                    "parent_id": pid,
                    "root_session_id": root_id,
                    "agent_name": agent_name,
                }
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    # 2. WorkBuddy: workbuddy.db -> spaces & sessions
    for dbp in _candidate_paths("WorkBuddy", "workbuddy.db", cfg):
        conn = _open_ro_sqlite(dbp)
        if not conn:
            continue
        try:
            space_map: dict[str, str] = {}
            try:
                for sp_id, sp_name in conn.execute("SELECT id, COALESCE(name, '') FROM spaces"):
                    if sp_id and sp_name:
                        space_map[str(sp_id)] = str(sp_name).strip()
            except Exception:
                pass
            rows = conn.execute(
                "SELECT id, COALESCE(NULLIF(custom_title, ''), title, ''), "
                "COALESCE(space_id, ''), COALESCE(group_title, ''), COALESCE(cwd, '') "
                "FROM sessions"
            ).fetchall()
            for sid, title, space_id, group_title, cwd in rows:
                if not sid:
                    continue
                grp = space_map.get(str(space_id), "") or str(group_title or "").strip() or _extract_dir_name(cwd)
                t_clean = str(title or "").strip()
                if t_clean or grp:
                    result[("WorkBuddy", str(sid))] = {
                        "title": t_clean,
                        "group": grp,
                        "is_subagent": False,
                        "parent_id": "",
                        "root_session_id": str(sid),
                        "agent_name": "",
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
                "COALESCE(NULLIF(custom_title, ''), title, ''), "
                "COALESCE(workspace_display_name, ''), COALESCE(display_cwd, ''), COALESCE(workspace, '') "
                "FROM conversations"
            ).fetchall()
            for cid, rsid, title, ws_disp, disp_cwd, ws_path in rows:
                clean = str(title or "").strip()
                grp = str(ws_disp or "").strip() or _extract_dir_name(disp_cwd) or _extract_dir_name(ws_path)
                if not clean and not grp:
                    continue
                meta = {
                    "title": clean,
                    "group": grp,
                    "is_subagent": False,
                    "parent_id": "",
                    "root_session_id": str(cid or rsid),
                    "agent_name": "",
                }
                if cid:
                    result[("CodeBuddy", str(cid))] = {**meta, "root_session_id": str(cid)}
                if rsid:
                    result[("CodeBuddy", str(rsid))] = {**meta, "root_session_id": str(rsid)}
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
            raw_oc: dict[str, tuple[str, str, str]] = {}
            try:
                rows = conn.execute(
                    "SELECT id, COALESCE(title, ''), COALESCE(parent_id, ''), COALESCE(agent, '') FROM session"
                ).fetchall()
                for sid, title, pid, agent in rows:
                    if sid:
                        raw_oc[str(sid)] = (str(title or "").strip(), str(pid or "").strip(), str(agent or "").strip())
            except Exception:
                rows = conn.execute("SELECT id, COALESCE(title, '') FROM session").fetchall()
                for sid, title in rows:
                    if sid:
                        raw_oc[str(sid)] = (str(title or "").strip(), "", "")

            for sid, (title, pid, agent) in raw_oc.items():
                is_sub = bool(pid)
                root_id = _trace_root_id(sid, lambda k: (raw_oc.get(k) or ("", "", ""))[1]) if is_sub else sid
                final_title = title
                if is_sub and not final_title:
                    final_title = f"子代理 · {agent}" if agent else f"子代理 ({sid[:8]})"
                if final_title or is_sub:
                    result[("OpenCode", sid)] = {
                        "title": final_title,
                        "group": "",
                        "is_subagent": is_sub,
                        "parent_id": pid,
                        "root_session_id": root_id,
                        "agent_name": agent,
                    }
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    return result
