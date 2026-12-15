# -*- coding: utf-8 -*-
"""Token Prism 独立可执行程序打包脚本（自动兼容 Conda 基础环境 DLL）。"""

from __future__ import annotations

import os
import sys

import PyInstaller.__main__


def main() -> None:
    root = os.path.dirname(os.path.abspath(__file__))
    os.chdir(root)

    args = [
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        "TokenPrism",
        "--icon",
        os.path.join("web", "icon.ico"),
        "--add-data",
        f"web{os.pathsep}web",
        "--collect-all",
        "webview",
        "--collect-all",
        "clr_loader",
        "--collect-all",
        "pythonnet",
    ]

    # 若基础 Python 来自 Anaconda/Miniconda，需将 Library\bin 中的底层 DLL 一并纳入
    lib_bin = os.path.join(sys.base_prefix, "Library", "bin")
    if os.path.isdir(lib_bin):
        os.environ["PATH"] = lib_bin + os.pathsep + os.environ.get("PATH", "")
        for dll_name in ("sqlite3.dll", "ffi.dll", "ffi-8.dll", "ffi-7.dll", "libexpat.dll", "liblzma.dll", "LIBBZ2.dll"):
            dll_path = os.path.join(lib_bin, dll_name)
            if os.path.isfile(dll_path):
                args.extend(["--add-binary", f"{dll_path}{os.pathsep}."])

    args.append("main.py")
    PyInstaller.__main__.run(args)


if __name__ == "__main__":
    main()
