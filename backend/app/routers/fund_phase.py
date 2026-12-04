"""分期资金看板路由：按治理期次核对到款，并驱动拨付凭单全流程。

所有金额字段单位为万元。业务返回沿用全站约定：动作结果为
{ ok: bool, message: str, ... }；超额驳回时 HTTP 仍为 200，
结构化原因放在 failure / 超额原因 中，便于审批界面逐笔说明。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.schemas import ActionPayload
from app.services.fund_phase import board
from app.store import store

router = APIRouter(prefix="/api", tags=["分期资金看板"])


class GenerateBody(BaseModel):
    project_code: str = "EN-831"
    phase_name: str = "一期"
    phase_id: int | None = None
    actor: str = "看板"


class CreateVoucherBody(BaseModel):
    project_code: str = "EN-831"
    phase_name: str = "一期"
    amount: float = Field(gt=0)
    actor: str = "乙"
    handler: str | None = None
    remark: str | None = None
    submit: bool = True


class ActorBody(BaseModel):
    actor: str = "甲（财务）"


class SubmitBody(BaseModel):
    actor: str = "甲（财务）"
    amount: float | None = Field(default=None, gt=0)


class ApproveBody(BaseModel):
    actor: str = "资金审批岗"


class ReceiptBody(BaseModel):
    voucher_no: str
    amount: float | None = Field(default=None, gt=0)
    receipt_no: str | None = None
    actor: str = "银行回执补报"
    at: str | None = None


class ReceiptOnVoucherBody(BaseModel):
    amount: float | None = Field(default=None, gt=0)
    receipt_no: str | None = None
    actor: str = "银行回执补报"
    at: str | None = None


@router.get("/fund-phase/dashboard")
def phase_dashboard(
    project_code: str | None = None,
    phase: str | None = None,
) -> dict[str, Any]:
    """分期资金看板：期次核签、已到款、已批准未到账、可再批准额度与凭单/事件。"""
    return board.dashboard(project_code=project_code, phase_name=phase)


# 常见路径别名，均指向同一看板聚合
@router.get("/fund-phase/board")
def phase_board_alias(
    project_code: str | None = None,
    phase: str | None = None,
) -> dict[str, Any]:
    return board.dashboard(project_code=project_code, phase_name=phase)


@router.get("/dashboard/fund-phase")
def dashboard_fund_phase_alias(
    project_code: str | None = None,
    phase: str | None = None,
) -> dict[str, Any]:
    return board.dashboard(project_code=project_code, phase_name=phase)


@router.get("/fund-phase/phases")
def list_phase_summaries() -> dict[str, Any]:
    return {"items": [board.summarize_phase(p) for p in board.phases()], "total": len(board.phases())}


@router.get("/fund-phase/vouchers")
def list_phase_vouchers(
    voucher_no: str | None = None,
    project_code: str | None = None,
    phase_name: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    rows = board.vouchers()
    if voucher_no:
        rows = [v for v in rows if str(v.get("凭单编号")) == voucher_no]
    if project_code:
        rows = [v for v in rows if str(v.get("工程编号")) == project_code]
    if phase_name:
        rows = [v for v in rows if str(v.get("期次")) == phase_name]
    if status:
        rows = [v for v in rows if v.get("status") == status]
    items = [board._voucher_view(v) for v in sorted(rows, key=lambda x: int(x.get("id", 0)))]
    return {"items": items, "total": len(items)}


@router.get("/fund-phase/vouchers/{voucher_no}")
def get_phase_voucher(voucher_no: str) -> dict[str, Any]:
    voucher = board.find_voucher(voucher_no)
    if voucher is None:
        return {"ok": False, "message": f"拨付凭单 {voucher_no} 不存在"}
    phase = board.find_phase(voucher.get("工程编号", ""), voucher.get("期次", ""))
    return {
        "ok": True,
        "voucher": board._voucher_view(voucher),
        "board": board.summarize_phase(phase) if phase else None,
        "checks": [c for c in board.checks() if c.get("凭单编号") == voucher_no],
    }


@router.get("/fund-phase/checks/{check_no}")
def get_quota_check(check_no: str) -> dict[str, Any]:
    check = board.find_check(check_no)
    if check is None:
        return {"ok": False, "message": f"额度核验单 {check_no} 不存在"}
    return {"ok": True, "check": check}


@router.get("/fund-phase/events")
def list_phase_events(voucher_no: str | None = None, project_code: str | None = None) -> dict[str, Any]:
    rows = board.events()
    if voucher_no:
        rows = [e for e in rows if e.get("凭单编号") == voucher_no]
    if project_code:
        rows = [e for e in rows if e.get("工程编号") == project_code]
    items = sorted(rows, key=lambda e: int(e.get("事件序号", e.get("id", 0))))
    return {"items": items, "total": len(items)}


@router.post("/fund-phase/generate-next")
def generate_next_voucher(body: GenerateBody) -> dict[str, Any]:
    """看板为治理期次生成下一笔拨付凭单（已有待领出凭单时幂等返回）。"""
    return board.generate_next(
        project_code=body.project_code,
        phase_name=body.phase_name,
        phase_id=body.phase_id,
        actor=body.actor,
    )


@router.post("/fund-phase/vouchers")
def create_voucher(body: CreateVoucherBody) -> dict[str, Any]:
    """经办人就同一治理期次提交一笔拨付申请（如乙的 15 万）。"""
    return board.create_application(
        project_code=body.project_code,
        phase_name=body.phase_name,
        amount=body.amount,
        actor=body.actor,
        handler=body.handler,
        remark=body.remark,
        submit=body.submit,
    )


@router.post("/fund-phase/vouchers/{voucher_no}/claim")
def claim_voucher(voucher_no: str, body: ActorBody) -> dict[str, Any]:
    """财务从看板领出凭单（如甲领出 FP-408）；领出不占用额度。"""
    return board.claim(voucher_no, body.actor)


@router.post("/fund-phase/vouchers/{voucher_no}/submit")
def submit_voucher(voucher_no: str, body: SubmitBody) -> dict[str, Any]:
    """领出人将凭单送审，可同时确认/修改申请金额；送审仍不占用额度。"""
    return board.submit(voucher_no, body.actor, body.amount)


@router.get("/fund-phase/vouchers/{voucher_no}/precheck")
def precheck_voucher_get(voucher_no: str, actor: str = "额度核验") -> dict[str, Any]:
    """批准前核验：凭单对应治理期次与当前可再批准额度（不写核验单）。"""
    return board.precheck(voucher_no, actor=actor, persist=False)


@router.post("/fund-phase/vouchers/{voucher_no}/precheck")
def precheck_voucher_post(voucher_no: str, body: ActorBody) -> dict[str, Any]:
    return board.precheck(voucher_no, actor=body.actor, persist=True)


@router.post("/fund-phase/vouchers/{voucher_no}/approve")
def approve_voucher(voucher_no: str, body: ApproveBody) -> dict[str, Any]:
    """批准核验闸门：超额时返回 ok=false 与结构化原因（其他凭单占用/银行未回包）。"""
    return board.approve(voucher_no, body.actor)


@router.post("/fund-phase/vouchers/{voucher_no}/receipt")
def report_voucher_receipt(voucher_no: str, body: ReceiptOnVoucherBody) -> dict[str, Any]:
    """补报某张凭单的银行回执；冻结的期次/金额/当时欠款保持不变。"""
    return board.report_receipt(
        voucher_no,
        amount=body.amount,
        receipt_no=body.receipt_no,
        actor=body.actor,
        at=body.at,
    )


@router.post("/fund-phase/receipts/report")
def report_receipt(body: ReceiptBody) -> dict[str, Any]:
    """银行回执补报的通用入口（按凭单编号）。"""
    return board.report_receipt(
        body.voucher_no,
        amount=body.amount,
        receipt_no=body.receipt_no,
        actor=body.actor,
        at=body.at,
    )


# ── 兼容全站通用动作约定：POST /api/fund_voucher/{id}/actions ──────────
# 本路由在 resource 路由器之前注册，字面路径优先于 /api/{module}/{id}/actions。
_ACTION_MAP = {
    "领出凭单": "claim",
    "领出": "claim",
    "看板领出": "claim",
    "提交送审": "submit",
    "提交申请": "submit",
    "送审": "submit",
    "批准核验": "approve",
    "批准拨付": "approve",
    "批准": "approve",
    "超额核验": "approve",
    "补报银行回执": "receipt",
    "银行回执补报": "receipt",
    "到账登记": "receipt",
    "回执补报": "receipt",
}


@router.post("/fund_voucher/{entry_id}/actions")
def fund_voucher_action(entry_id: int, payload: ActionPayload) -> dict[str, Any]:
    voucher = store.find("fund_voucher", entry_id)
    if voucher is None:
        return {"ok": False, "message": f"拨付凭单 {entry_id} 不存在或已归档"}
    voucher_no = str(voucher.get("凭单编号"))
    action = _ACTION_MAP.get(payload.action.strip())
    actor = payload.actor or str(voucher.get("领出人") or voucher.get("经办人") or "经办人")
    if action == "claim":
        return board.claim(voucher_no, actor)
    if action == "submit":
        return board.submit(voucher_no, actor, payload.amount)
    if action == "approve":
        return board.approve(voucher_no, actor)
    if action == "receipt":
        return board.report_receipt(
            voucher_no, amount=payload.amount, receipt_no=payload.receipt_no, actor=actor)
    return {"ok": False,
            "message": f"动作「{payload.action}」不属于分期资金凭单流程；"
                       "可用：领出凭单、提交送审、批准核验、补报银行回执"}
