"""资金拨付领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

资金工作台展示的审批额度来自凭单关联工程所对应的治理期次
（fund_allocate.关联工程 -> engineering_treat.工程编号 -> engineering_phase）。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


PHASE_DERIVED_FIELDS = [
    "关联治理期次",
    "期次核签额度(万元)",
    "期次已到款(万元)",
    "期次可再批准额度(万元)",
    "工程尚欠(万元)",
]


def enrich_fund_row(row: dict[str, Any]) -> dict[str, Any]:
    """沿 资金台账 -> 治理工程 -> 工程编号 -> 治理期次 挂接审批额度与欠款。"""
    from app.services.fund_phase import board

    linked = str(row.get("关联工程") or "").strip()
    code = ""
    if linked.startswith("engineering_treat-"):
        suffix = linked.split("-", 1)[1]
        try:
            eng = store.find("engineering_treat", int(suffix))
        except ValueError:
            eng = None
        if eng:
            code = str(eng.get("工程编号") or "").strip()
    if not code:
        return row
    brief = board.quota_brief_for_engineering(code)
    if brief is None:
        return row
    row["关联治理期次"] = "、".join(f"{code}·{name}" for name in brief["期次"])
    row["期次核签额度(万元)"] = brief["核签额度合计"]
    row["期次已到款(万元)"] = brief["已到款合计"]
    row["期次可再批准额度(万元)"] = brief["可再批准额度合计"]
    row["工程尚欠(万元)"] = brief["工程尚欠合计"]
    row["审批额度来源"] = f"治理期次 {code}（分期资金看板实时汇总）"
    row["期次额度明细"] = brief["phases"]
    return row


class FundAllocateService(BaseModuleService):
    MODULE = "fund_allocate"
    ENTITY = "资金台账"
    OPERATION_TERM = "提交申请"
    ACTION_HOLD = None
    LIST_FIELDS = ["项目名称", "关联工程", "资金来源", "申请金额", "批准金额", "到账金额", "经办人", "登记日期", "备注说明"]
    REQUIRED_FIELDS = ["项目名称", "资金来源", "申请金额"]
    STATUS_ORDER = ["待申请", "已申请", "已批准", "已拨付", "已使用"]
    ACTION_RULES = {"提交申请": "已申请", "批准拨付": "已批准", "到账登记": "已拨付", "使用登记": "已使用"}
    NEGATIVE_ACTIONS = []

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        items, total = super().list_entries(**kwargs)
        return [enrich_fund_row(dict(row)) for row in items], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        row = super().get_entry(entry_id)
        return enrich_fund_row(dict(row)) if row else None
