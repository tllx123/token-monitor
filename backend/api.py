# -*- coding: utf-8 -*-
"""统一前后端 API 接口层，同时兼容 PyWebView js_api 与本地 HTTP 服务。"""

from __future__ import annotations

import os
from typing import Any

from .aggregator import build_csv_export, get_all_models_with_pricing, query_dashboard
from .cache_db import sync_all
from .parsers import DEFAULT_SOURCES
from .pricing import DEFAULT_PRICING, load_config, save_config
from .session_detail import get_session_detail as fetch_session_detail


class AppAPI:
    """暴露给前端页面的桌面与 Web API 控制器。"""

    def __init__(self) -> None:
        self._window = None
        self._last_sync_report: dict[str, Any] = {}

    def attach_window(self, window: Any) -> None:
        """绑定 PyWebView 窗口实例，用于原生保存文件弹窗。"""
        self._window = window

    def refresh_data(self, force: bool = False) -> dict[str, Any]:
        """执行增量或全量数据扫描并更新缓存。"""
        cfg = load_config()
        report = sync_all(cfg, force=bool(force))
        self._last_sync_report = report
        return report

    def get_dashboard(self, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """获取仪表盘全部聚合数据。"""
        cfg = load_config()
        if not self._last_sync_report:
            self._last_sync_report = sync_all(cfg, force=False)
        data = query_dashboard(params or {}, cfg)
        data["sync_report"] = self._last_sync_report
        return data

    def get_session_detail(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """获取指定会话的标题、模型汇总以及逐问明细。"""
        cfg = load_config()
        p = payload or {}
        return fetch_session_detail(
            source=str(p.get("source") or ""),
            session_id=str(p.get("session_id") or ""),
            cfg=cfg,
            start_date=str(p.get("start_date") or ""),
            end_date=str(p.get("end_date") or ""),
        )

    def get_pricing(self) -> dict[str, Any]:
        """获取所有模型的单价配置与汇率币种设置。"""
        cfg = load_config()
        return {
            "currency": cfg.get("currency", "CNY"),
            "exchange_rate": float(cfg.get("exchange_rate") or 7.25),
            "models": get_all_models_with_pricing(cfg),
            "default_keys": sorted(DEFAULT_PRICING.keys()),
        }

    def save_pricing(self, payload: dict[str, Any]) -> dict[str, Any]:
        """保存用户自定义模型单价、币种与汇率。"""
        cfg = load_config()
        if "currency" in payload and payload["currency"] in ("CNY", "USD"):
            cfg["currency"] = payload["currency"]
        if "exchange_rate" in payload:
            try:
                rate = float(payload["exchange_rate"])
                if rate > 0:
                    cfg["exchange_rate"] = round(rate, 4)
            except Exception:
                pass
        if isinstance(payload.get("custom_pricing"), dict):
            cleaned: dict[str, dict[str, float]] = {}
            for mod, prices in payload["custom_pricing"].items():
                if not mod or not isinstance(prices, dict):
                    continue
                cleaned[str(mod).strip()] = {
                    "input": max(0.0, float(prices.get("input") or 0.0)),
                    "cache_read": max(0.0, float(prices.get("cache_read") or 0.0)),
                    "cache_write": max(0.0, float(prices.get("cache_write") or 0.0)),
                    "output": max(0.0, float(prices.get("output") or 0.0)),
                }
            cfg["custom_pricing"] = cleaned
        save_config(cfg)
        return self.get_pricing()

    def reset_pricing(self) -> dict[str, Any]:
        """清空用户自定义单价覆盖，恢复内置默认参考单价。"""
        cfg = load_config()
        cfg["custom_pricing"] = {}
        save_config(cfg)
        return self.get_pricing()

    def get_settings(self) -> dict[str, Any]:
        """获取主题、启用数据源与扫描目录配置。"""
        cfg = load_config()
        if not self._last_sync_report:
            self._last_sync_report = sync_all(cfg, force=False)
        return {
            "theme": cfg.get("theme", "light"),
            "currency": cfg.get("currency", "CNY"),
            "exchange_rate": float(cfg.get("exchange_rate") or 7.25),
            "enabled_sources": cfg.get("enabled_sources") or list(DEFAULT_SOURCES.keys()),
            "custom_dirs": cfg.get("custom_dirs") or {},
            "default_sources": {
                k: {"label": v["label"], "dirs": v["dirs"]} for k, v in DEFAULT_SOURCES.items()
            },
            "sync_report": self._last_sync_report,
        }

    def save_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        """保存主题、数据源开关或自定义扫描路径。"""
        cfg = load_config()
        resync = False
        if payload.get("theme") in ("light", "dark"):
            cfg["theme"] = payload["theme"]
        if payload.get("currency") in ("CNY", "USD"):
            cfg["currency"] = payload["currency"]
        if "enabled_sources" in payload and isinstance(payload["enabled_sources"], list):
            cfg["enabled_sources"] = [str(s) for s in payload["enabled_sources"]]
            resync = True
        if "custom_dirs" in payload and isinstance(payload["custom_dirs"], dict):
            cleaned_dirs: dict[str, list[str]] = {}
            for src, dirs in payload["custom_dirs"].items():
                if isinstance(dirs, list):
                    cleaned_dirs[src] = [str(d).strip() for d in dirs if str(d).strip()]
            cfg["custom_dirs"] = cleaned_dirs
            resync = True
        save_config(cfg)
        if resync:
            self._last_sync_report = sync_all(cfg, force=False)
        return self.get_settings()

    def export_csv(self, params: dict[str, Any], table_type: str = "source_model") -> dict[str, Any]:
        """生成 CSV；在桌面窗体模式下弹出系统原生保存对话框。"""
        cfg = load_config()
        csv_text = build_csv_export(params or {}, table_type, cfg)
        filename = f"token-usage-{table_type}.csv"
        if self._window is not None:
            try:
                import webview

                save_paths = self._window.create_file_dialog(
                    webview.FileDialog.SAVE if hasattr(webview, "FileDialog") else webview.SAVE_DIALOG,
                    save_filename=filename,
                    file_types=("CSV 文件 (*.csv)",),
                )
                if not save_paths:
                    return {"saved": False, "canceled": True}
                out_path = save_paths[0] if isinstance(save_paths, (list, tuple)) else save_paths
                with open(out_path, "w", encoding="utf-8", newline="") as f:
                    f.write(csv_text)
                return {"saved": True, "path": out_path}
            except Exception as e:
                return {"saved": False, "error": str(e), "csv": csv_text, "filename": filename}
        return {"saved": False, "csv": csv_text, "filename": filename}
