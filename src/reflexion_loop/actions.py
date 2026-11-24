"""行动码：评估问题码 → 可执行改进行动 的统一映射（评估器、反思器、模拟 Actor 共用）。"""

from __future__ import annotations

FALLBACK_ACTION = "revise_general"

#: 问题码 → 行动码。Reflector 按问题权重排序后去重映射成 actions。
ACTION_BY_ISSUE: dict[str, str] = {
    # 文案场景
    "missing_keyword": "add_keywords",
    "missing_cta": "add_cta",
    "too_short": "expand_length",
    "too_long": "trim_length",
    "forbidden_word": "remove_forbidden",
    "missing_engagement": "add_engagement",
    "hard_to_read": "improve_readability",
    # SQL 修复场景
    "missing_status_filter": "add_status_filter",
    "missing_aggregation": "add_aggregation",
    "non_sargable_date_filter": "fix_date_range",
    "missing_order_desc": "fix_order_desc",
    "missing_limit": "add_limit",
}

#: 行动码的中文说明：写进反思指令，也作为长期记忆里的通用经验文本。
ACTION_DESCRIPTIONS: dict[str, str] = {
    "add_keywords": "补齐缺失的核心卖点关键词",
    "add_cta": "补充行动号召（CTA）",
    "expand_length": "扩写篇幅到目标区间",
    "trim_length": "压缩篇幅到目标区间",
    "remove_forbidden": "删除广告法极限词/禁用词",
    "add_engagement": "增加 emoji 提升互动感",
    "improve_readability": "拆句，降低平均句长",
    "add_status_filter": "补充 status 过滤条件",
    "add_aggregation": "按维度聚合（GROUP BY + SUM，去掉明细列）",
    "fix_date_range": "改为可走索引的日期范围过滤",
    "fix_order_desc": "按聚合指标降序排序",
    "add_limit": "追加 LIMIT TopN",
    FALLBACK_ACTION: "围绕评估意见整体重写",
}


def action_for_issue(code: str) -> str | None:
    """问题码映射为行动码；未知问题码返回 None（由 Reflector 走兜底重写）。"""
    return ACTION_BY_ISSUE.get(code)


def describe_action(action: str) -> str:
    """行动码的中文说明。"""
    return ACTION_DESCRIPTIONS.get(action, "按反思意见改写")
