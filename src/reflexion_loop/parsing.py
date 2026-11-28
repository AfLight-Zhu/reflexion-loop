"""从 LLM 文本输出中稳健地提取 JSON 对象（容忍代码块包裹与前后废话）。"""

from __future__ import annotations

import json
import re
from typing import Any


def extract_json_object(text: str) -> dict[str, Any]:
    """提取第一个 JSON 对象；失败抛 ValueError（由调用方转换为降级逻辑）。"""
    stripped = (text or "").strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```[a-zA-Z]*\s*", "", stripped)
        stripped = re.sub(r"\s*```$", "", stripped)
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("输出中未找到 JSON 对象")
    payload: Any = json.loads(stripped[start : end + 1])
    if not isinstance(payload, dict):
        raise ValueError("JSON 顶层必须是对象")
    return payload
