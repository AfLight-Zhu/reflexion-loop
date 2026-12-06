"""内置演示场景：文案迭代优化（copywriting）与 SQL 错误自修复（sql_repair）。

所有规则、初始草稿模板均为演示数据（demo），不代表真实业务指标；
接入真实业务时只需提供自己的 ``TaskSpec`` + 评估器即可，引擎无需改动。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .models import TaskSpec

COPYWRITING_RULES: dict[str, Any] = {
    "min_chars": 60,
    "max_chars": 140,
    "must_include": ["随手记", "自动记账", "3秒"],
    "cta_keywords": ["立即", "下载", "点击", "试试", "体验", "抢"],
    "forbidden_words": ["最好", "第一", "绝对", "100%"],
    "max_avg_sentence_chars": 30,
    # 以下模板仅供 SimulatedActor 离线使用，真实 LLM 场景可省略
    "keyword_sentence": "「{k0}」支持{k1}，{k2}完成一笔记录。",
    "cta_sentence": "立即下载体验，轻松管理每一笔开销！",
}

SQL_REPAIR_RULES: dict[str, Any] = {
    "status_value": "completed",
    "group_column": "channel",
    "sum_column": "amount",
    "alias": "total_amount",
    "date_column": "created_at",
    "date_from": "2026-01-01",
    "date_to": "2027-01-01",
    "top_n": 5,
    "detail_columns": ["order_id"],
}


def build_copywriting_task(
    *,
    task_id: str = "copywriting-001",
    product: str = "随手记",
    must_include: Sequence[str] | None = None,
    keyword_sentence: str = "「{k0}」支持{k1}，{k2}完成一笔记录。",
    max_iterations: int | None = None,
) -> TaskSpec:
    """构造文案迭代任务：60~140 字社交渠道推广文案，六维规则评估。"""
    rules: dict[str, Any] = dict(COPYWRITING_RULES)
    if must_include is not None:
        rules["must_include"] = list(must_include)
    rules["keyword_sentence"] = keyword_sentence
    keywords = "、".join(rules["must_include"])
    goal = (
        f"为都市白领写一条 {rules['min_chars']}~{rules['max_chars']} 字的「{product}」记账 App "
        f"社交渠道推广文案：必须自然带出「{keywords}」，结尾有行动号召，不使用广告法极限词，"
        "至少带 1 个 emoji，避免过长句子。"
    )
    return TaskSpec(
        task_id=task_id,
        task_type="copywriting",
        goal=goal,
        rules=rules,
        max_iterations=max_iterations,
        metadata={"product": product, "scenario": "copywriting"},
    )


def build_second_copywriting_task(*, task_id: str = "copywriting-002") -> TaskSpec:
    """第二个同类任务（不同产品），用于演示长期记忆跨任务复用。"""
    return build_copywriting_task(
        task_id=task_id,
        product="轻记账",
        must_include=["轻记账", "一键导入", "3秒对账"],
        keyword_sentence="「{k0}」支持{k1}，{k2}更省心。",
    )


def build_sql_repair_task(
    *, task_id: str = "sql-repair-001", max_iterations: int | None = None
) -> TaskSpec:
    """构造 SQL 自修复任务：统计 2026 年各渠道已完成订单金额 Top 5。"""
    goal = (
        "修复下面这条 MySQL 统计 SQL：统计 2026 年每个渠道（channel）已完成（status='completed'）"
        "订单的总金额，按金额从高到低取前 5 名。要求：日期过滤可走索引、只输出渠道与汇总金额"
        "（别名 total_amount）、结果正确。"
    )
    return TaskSpec(
        task_id=task_id,
        task_type="sql_repair",
        goal=goal,
        rules=dict(SQL_REPAIR_RULES),
        max_iterations=max_iterations,
        metadata={"scenario": "sql_repair"},
    )


#: CLI / 脚本可用的场景构造器
SCENARIO_BUILDERS: dict[str, Any] = {
    "copywriting": build_copywriting_task,
    "sql_repair": build_sql_repair_task,
}
