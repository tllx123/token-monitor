# -*- coding: utf-8 -*-
"""模型单价配置管理与费用估算引擎（美元 / 百万 Token）。"""

from __future__ import annotations

import copy
import json
import os
from typing import Any

CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".token-monitor")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

# 内置参考单价表（USD / 1M Tokens: input, cache_read, cache_write, output）
DEFAULT_PRICING: dict[str, dict[str, float]] = {
    # Gemini 4 系列（参考同级旗舰/轻量档位）
    "Gemini 4 Hydrogen (High)": {"input": 1.25, "cache_read": 0.125, "cache_write": 0.3125, "output": 10.00},
    "Gemini 4 Hydrogen (Medium)": {"input": 1.25, "cache_read": 0.125, "cache_write": 0.3125, "output": 10.00},
    "Gemini 4 Hydrogen (Low)": {"input": 1.25, "cache_read": 0.125, "cache_write": 0.3125, "output": 10.00},
    "Gemini 4 Hydrogen (XHigh)": {"input": 1.25, "cache_read": 0.125, "cache_write": 0.3125, "output": 10.00},
    "Gemini 4 Hydrogen Tiered (High)": {"input": 1.25, "cache_read": 0.125, "cache_write": 0.3125, "output": 10.00},
    "Gemini 4 Hydrogen (Orchestrator)": {"input": 1.25, "cache_read": 0.125, "cache_write": 0.3125, "output": 10.00},
    "Gemini 4 Neon (High)": {"input": 2.00, "cache_read": 0.20, "cache_write": 0.50, "output": 12.00},
    "Gemini 4 Neon (Medium)": {"input": 2.00, "cache_read": 0.20, "cache_write": 0.50, "output": 12.00},
    "Gemini 4 Neon (Low)": {"input": 2.00, "cache_read": 0.20, "cache_write": 0.50, "output": 12.00},
    "Gemini Pro Orchestrator (Neon)": {"input": 2.00, "cache_read": 0.20, "cache_write": 0.50, "output": 12.00},
    "Gemini 4 Argon (High)": {"input": 0.50, "cache_read": 0.05, "cache_write": 0.125, "output": 3.00},
    "Gemini 4 Argon (Medium)": {"input": 0.50, "cache_read": 0.05, "cache_write": 0.125, "output": 3.00},
    "Gemini 4 Argon (Low)": {"input": 0.50, "cache_read": 0.05, "cache_write": 0.125, "output": 3.00},
    "Orchestrator (Argon)": {"input": 0.50, "cache_read": 0.05, "cache_write": 0.125, "output": 3.00},
    "Gemini 4 Carbon (High)": {"input": 0.30, "cache_read": 0.03, "cache_write": 0.075, "output": 2.00},
    "Gemini Pro Orchestrator (G1 Pro)": {"input": 1.25, "cache_read": 0.125, "cache_write": 0.3125, "output": 10.00},
    # Gemini 3.x / 2.5 系列
    "Gemini 3.8 Flash (High)": {"input": 0.30, "cache_read": 0.03, "cache_write": 0.075, "output": 2.50},
    "Gemini 3.8 Flash (Medium)": {"input": 0.30, "cache_read": 0.03, "cache_write": 0.075, "output": 2.50},
    "gemini-3.8-flash-tiered": {"input": 0.30, "cache_read": 0.03, "cache_write": 0.075, "output": 2.50},
    "Gemini 3.6 Flash (High)": {"input": 0.30, "cache_read": 0.03, "cache_write": 0.075, "output": 2.50},
    "Gemini Flash Worker": {"input": 0.15, "cache_read": 0.015, "cache_write": 0.0375, "output": 0.60},
    "Gemini Flash": {"input": 0.15, "cache_read": 0.015, "cache_write": 0.0375, "output": 0.60},
    "gemini-2.5-pro": {"input": 1.25, "cache_read": 0.31, "cache_write": 0.3125, "output": 10.00},
    "gemini-3-flash-preview": {"input": 0.50, "cache_read": 0.05, "cache_write": 0.125, "output": 3.00},
    "gemini-3-pro-preview": {"input": 2.00, "cache_read": 0.20, "cache_write": 0.50, "output": 12.00},
    # Claude 系列
    "Claude Sonnet 5.5 (High)": {"input": 3.00, "cache_read": 0.30, "cache_write": 3.75, "output": 15.00},
    "Claude Sonnet 5.5 (Medium)": {"input": 3.00, "cache_read": 0.30, "cache_write": 3.75, "output": 15.00},
    "Claude Opus 5.5 (High)": {"input": 15.00, "cache_read": 1.50, "cache_write": 18.75, "output": 75.00},
    "Claude Opus 5.5 (Medium)": {"input": 15.00, "cache_read": 1.50, "cache_write": 18.75, "output": 75.00},
    "claude-sonnet-4-6": {"input": 3.00, "cache_read": 0.30, "cache_write": 3.75, "output": 15.00},
    "claude-opus-4-8": {"input": 15.00, "cache_read": 1.50, "cache_write": 18.75, "output": 75.00},
    "claude-haiku-4-5": {"input": 0.80, "cache_read": 0.08, "cache_write": 1.00, "output": 4.00},
    # DeepSeek 系列（按公开 API 参考价折算 USD）
    "deepseek-v4.1-flash": {"input": 0.28, "cache_read": 0.028, "cache_write": 0.28, "output": 0.42},
    "deepseek-v4-flash-free": {"input": 0.00, "cache_read": 0.00, "cache_write": 0.00, "output": 0.00},
    # 智谱 GLM 系列
    "glm-5.3-flash": {"input": 0.14, "cache_read": 0.028, "cache_write": 0.14, "output": 0.56},
    "glm-5.3-flashx": {"input": 0.28, "cache_read": 0.056, "cache_write": 0.28, "output": 1.12},
    "glm-5": {"input": 0.80, "cache_read": 0.16, "cache_write": 0.80, "output": 2.20},
    "glm-5.1": {"input": 0.80, "cache_read": 0.16, "cache_write": 0.80, "output": 2.20},
    "glm-5.2": {"input": 0.80, "cache_read": 0.16, "cache_write": 0.80, "output": 2.20},
    # OpenAI GPT 系列
    "gpt-5.2": {"input": 1.75, "cache_read": 0.175, "cache_write": 0.0, "output": 14.00},
    "gpt-5.2-codex": {"input": 1.75, "cache_read": 0.175, "cache_write": 0.0, "output": 14.00},
    "gpt-5.5": {"input": 2.50, "cache_read": 0.25, "cache_write": 0.0, "output": 15.00},
    # 免费/内部辅助项
    "hy4-free": {"input": 0.00, "cache_read": 0.00, "cache_write": 0.00, "output": 0.00},
    "hy4-flash-free": {"input": 0.00, "cache_read": 0.00, "cache_write": 0.00, "output": 0.00},
    "minimax-m2.5-free": {"input": 0.00, "cache_read": 0.00, "cache_write": 0.00, "output": 0.00},
    "Checkpoint / Context Compaction": {"input": 0.30, "cache_read": 0.03, "cache_write": 0.075, "output": 2.00},
}

DEFAULT_CONFIG: dict[str, Any] = {
    "theme": "light",
    "currency": "CNY",
    "exchange_rate": 7.25,
    "enabled_sources": [
        "Antigravity",
        "WorkBuddy",
        "CodeBuddy",
        "Claude Code",
        "Codex",
        "OpenCode",
        "Gemini CLI",
    ],
    "custom_dirs": {},
    "custom_pricing": {},
}


def load_config() -> dict[str, Any]:
    """加载用户配置，若不存在则返回默认配置的深拷贝。"""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                user_cfg = json.load(f)
            if isinstance(user_cfg, dict):
                for k, v in user_cfg.items():
                    if k in cfg:
                        cfg[k] = v
        except Exception:
            pass
    return cfg


def save_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """持久化用户配置到 ~/.token-monitor/config.json。"""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    merged = copy.deepcopy(DEFAULT_CONFIG)
    for k in merged:
        if k in cfg:
            merged[k] = cfg[k]
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    return merged


def _match_fallback_pricing(model: str) -> tuple[dict[str, float] | None, str]:
    """对未在精确表中的模型按关键字兜底匹配，返回 (单价dict或None, 状态)。"""
    low = model.lower()
    if "free" in low:
        return {"input": 0.0, "cache_read": 0.0, "cache_write": 0.0, "output": 0.0}, "fallback"
    if "hydrogen" in low:
        return DEFAULT_PRICING["Gemini 4 Hydrogen (High)"], "fallback"
    if "neon" in low:
        return DEFAULT_PRICING["Gemini 4 Neon (High)"], "fallback"
    if "argon" in low:
        return DEFAULT_PRICING["Gemini 4 Argon (High)"], "fallback"
    if "carbon" in low:
        return DEFAULT_PRICING["Gemini 4 Carbon (High)"], "fallback"
    if "opus" in low:
        return DEFAULT_PRICING["Claude Opus 5.5 (High)"], "fallback"
    if "sonnet" in low:
        return DEFAULT_PRICING["Claude Sonnet 5.5 (High)"], "fallback"
    if "haiku" in low:
        return DEFAULT_PRICING["claude-haiku-4-5"], "fallback"
    if "deepseek" in low:
        return DEFAULT_PRICING["deepseek-v4.1-flash"], "fallback"
    if "glm" in low:
        return DEFAULT_PRICING["glm-5.3-flash"], "fallback"
    if "flash" in low:
        return DEFAULT_PRICING["Gemini 3.8 Flash (High)"], "fallback"
    if "gpt-5" in low:
        return DEFAULT_PRICING["gpt-5.2"], "fallback"
    return None, "unpriced"


def resolve_model_pricing(model: str, custom_pricing: dict[str, dict[str, float]]) -> tuple[dict[str, float] | None, str]:
    """解析单个模型的单价和来源状态: custom / default / fallback / unpriced。"""
    if model in custom_pricing and isinstance(custom_pricing[model], dict):
        p = custom_pricing[model]
        return {
            "input": float(p.get("input", 0.0)),
            "cache_read": float(p.get("cache_read", 0.0)),
            "cache_write": float(p.get("cache_write", 0.0)),
            "output": float(p.get("output", 0.0)),
        }, "custom"
    if model in DEFAULT_PRICING:
        return DEFAULT_PRICING[model], "default"
    return _match_fallback_pricing(model)


def calculate_cost(
    model: str,
    input_tokens: int,
    cache_read_tokens: int,
    cache_write_tokens: int,
    output_tokens: int,
    cfg: dict[str, Any],
) -> tuple[float, float, str]:
    """
    计算单组用量的估算费用。
    返回: (usd_cost, display_cost, status)
    """
    custom_pricing = cfg.get("custom_pricing") or {}
    price, status = resolve_model_pricing(model, custom_pricing)
    if price is None:
        return 0.0, 0.0, "unpriced"
    usd = (
        (input_tokens * price["input"])
        + (cache_read_tokens * price["cache_read"])
        + (cache_write_tokens * price["cache_write"])
        + (output_tokens * price["output"])
    ) / 1_000_000.0
    rate = float(cfg.get("exchange_rate") or 7.25)
    currency = cfg.get("currency", "CNY")
    disp = usd * rate if currency == "CNY" else usd
    return usd, disp, status
