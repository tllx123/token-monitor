# -*- coding: utf-8 -*-
"""Token Prism · 本地 AI Token 用量监控桌面程序入口。"""

from __future__ import annotations

import argparse
import functools
import json
import os
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from backend.api import AppAPI


def _resource_path(rel_path: str) -> str:
    """兼容源码运行与 PyInstaller 打包后的资源路径解析。"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel_path)


def _make_handler(web_dir: str, api: AppAPI):
    class QuietHandler(SimpleHTTPRequestHandler):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, directory=web_dir, **kwargs)

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: Any) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            body = self.rfile.read(length).decode("utf-8", errors="ignore")
            try:
                data = json.loads(body)
                return data if isinstance(data, dict) else {}
            except Exception:
                return {}

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/api/pricing":
                self._send_json(200, api.get_pricing())
                return
            if parsed.path == "/api/settings":
                self._send_json(200, api.get_settings())
                return
            if parsed.path == "/api/health":
                self._send_json(200, {"ok": True})
                return
            if parsed.path == "/":
                self.path = "/index.html"
            super().do_GET()

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            payload = self._read_json()
            try:
                if parsed.path == "/api/dashboard":
                    self._send_json(200, api.get_dashboard(payload))
                elif parsed.path == "/api/session_detail":
                    self._send_json(200, api.get_session_detail(payload))
                elif parsed.path == "/api/refresh":
                    self._send_json(200, api.refresh_data(bool(payload.get("force", False))))
                elif parsed.path == "/api/pricing":
                    self._send_json(200, api.save_pricing(payload))
                elif parsed.path == "/api/pricing/reset":
                    self._send_json(200, api.reset_pricing())
                elif parsed.path == "/api/settings":
                    self._send_json(200, api.save_settings(payload))
                elif parsed.path == "/api/export":
                    res = api.export_csv(payload.get("params") or {}, str(payload.get("table_type") or "source_model"))
                    self._send_json(200, res)
                else:
                    self._send_json(404, {"error": "Not found"})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})

    return QuietHandler


def start_local_server(api: AppAPI, port: int = 0) -> tuple[ThreadingHTTPServer, int]:
    """启动仅监听 127.0.0.1 的轻量本地静态+API服务。"""
    web_dir = _resource_path("web")
    handler = _make_handler(web_dir, api)
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    actual_port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, actual_port


def run_cli_check(api: AppAPI) -> None:
    """运行全量数据扫描并输出各月份与各软件汇总报告，供校验使用。"""
    report = api.refresh_data(force=True)
    print("=== 同步完成 ===", json.dumps(report, ensure_ascii=False, indent=2))
    for ym, start_d, end_d in [("2026-11", "2026-11-01", "2026-11-30"), ("2026-12", "2026-12-01", "2026-12-31")]:
        dash = api.get_dashboard({"start_date": start_d, "end_date": end_d, "granularity": "day"})
        kpi = dash["kpi"]
        print(f"\n=== {ym} ({start_d} ~ {end_d}) ===")
        print(
            f"总计={kpi['total_tokens']:,} | 新增输入={kpi['input_tokens']:,} | "
            f"缓存读取={kpi['cache_read_tokens']:,} | 缓存写入={kpi['cache_write_tokens']:,} | "
            f"输出={kpi['output_tokens']:,} | 调用={kpi['calls']:,} | 预估费用=¥{kpi['cost_display']:.2f}"
        )
        for s in dash["by_source"]:
            print(f"  - {s['source']:12s}: {s['total_tokens']:14,d} (调用 {s['calls']:,}, 会话 {s['sessions']:,}, ¥{s['cost_display']:.2f})")


def main() -> None:
    parser = argparse.ArgumentParser(description="Token Prism · 本地 AI Token 用量监控")
    parser.add_argument("--web", action="store_true", help="仅以本地 Web 服务模式启动（便于浏览器预览）")
    parser.add_argument("--port", type=int, default=18923, help="--web 模式监听端口")
    parser.add_argument("--check", action="store_true", help="运行数据扫描自检并打印统计结果")
    args = parser.parse_args()

    api = AppAPI()
    if args.check:
        run_cli_check(api)
        return

    if args.web:
        server, actual_port = start_local_server(api, port=args.port)
        print(f"Token Prism Web 服务已启动: http://127.0.0.1:{actual_port}")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            server.shutdown()
        return

    import webview

    # 在 Windows 下设置独立 AppUserModelID，避免任务栏归并到默认 pythonw 图标
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TokenPrism.Monitor.Desktop")
        except Exception:
            pass

    # 启动桌面窗口前先做一次快速增量同步，确保打开即有数据
    api.refresh_data(force=False)
    server, actual_port = start_local_server(api, port=0)
    url = f"http://127.0.0.1:{actual_port}/index.html"
    icon_file = _resource_path(os.path.join("web", "icon.ico"))
    icon_arg = icon_file if os.path.isfile(icon_file) else None
    window = webview.create_window(
        "Token Prism · AI Token 用量透镜",
        url=url,
        js_api=api,
        width=1440,
        height=920,
        min_size=(1100, 720),
        text_select=True,
    )
    api.attach_window(window)
    try:
        webview.start(gui="edgechromium", icon=icon_arg)
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
