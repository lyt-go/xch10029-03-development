"""工程治理领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

工程列表中的「欠款 / 期次额度」不是工程行上的手工字段，而是来自其关联的
治理期次（engineering_phase，按 工程编号 关联），由分期资金看板服务实时汇总。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


# 工程列表附加的派生列（只读，不参与登记/导出写入）
PHASE_DERIVED_FIELDS = [
    "关联治理期次",
    "期次核签额度(万元)",
    "期次已到款(万元)",
    "期次可再批准额度(万元)",
    "工程尚欠(万元)",
]


def enrich_engineering_row(row: dict[str, Any]) -> dict[str, Any]:
    """把关联治理期次的核签/到款/欠款/可批准额度挂到工程行上。"""
    code = str(row.get("工程编号") or "").strip()
    if not code:
        return row
    # 懒加载避免 services 包初始化循环
    from app.services.fund_phase import board

    brief = board.quota_brief_for_engineering(code)
    if brief is None:
        return row
    row["关联治理期次"] = "、".join(f"{code}·{name}" for name in brief["期次"])
    row["期次核签额度(万元)"] = brief["核签额度合计"]
    row["期次已到款(万元)"] = brief["已到款合计"]
    row["期次可再批准额度(万元)"] = brief["可再批准额度合计"]
    row["工程尚欠(万元)"] = brief["工程尚欠合计"]
    row["期次额度明细"] = brief["phases"]
    return row


class EngineeringTreatService(BaseModuleService):
    MODULE = "engineering_treat"
    ENTITY = "治理工程"
    OPERATION_TERM = "批准立项"
    ACTION_HOLD = None
    LIST_FIELDS = ["工程编号", "关联隐患点", "工程类型", "承建单位", "工程进度", "投资金额", "监理单位", "开工日期", "备注说明"]
    REQUIRED_FIELDS = ["工程编号", "工程类型", "承建单位"]
    STATUS_ORDER = ["待立项", "施工中", "已竣工", "验收中", "已验收"]
    ACTION_RULES = {"批准立项": "施工中", "开工登记": "已竣工", "竣工登记": "验收中", "验收通过": "已验收"}
    NEGATIVE_ACTIONS = []

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        items, total = super().list_entries(**kwargs)
        return [enrich_engineering_row(dict(row)) for row in items], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        row = super().get_entry(entry_id)
        return enrich_engineering_row(dict(row)) if row else None
