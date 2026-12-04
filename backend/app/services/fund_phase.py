"""分期资金看板领域服务。

核心口径（金额单位统一为「万元」）：
- 核对键严格为 (工程编号, 期次)：同名工程（工程编号不同）与同一工程的其他期次
  的到款一律不得计入目标期次。
- 已到款：bank_receipt 中「回执状态=已回包」且键匹配的金额合计（现金口径）。
- 已批准未到账（在途）：fund_voucher 中 status=已批准 且回执未回包的批准金额。
- 批准占用：status ∈ {已批准, 已到账, 已使用} 的凭单批准金额合计；
  新批准后该合计（本期有效拨付总额）不得超过 engineering_phase.核签额度。
- 工程尚欠（现金口径）= 核签额度 - 已到款。银行回执回包只改变到款/欠款，
  不改变凭单冻结的核签期次、金额与当时欠款。
- 领出、送审（未批准）不占用额度；额度在「批准」通过时占用，驳回不占用。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

AMOUNT_UNIT = "万元"

# 计入批准额度占用的凭单状态
OCCUPY_STATUSES = {"已批准", "已到账", "已使用"}
# 银行回执已回包的回执状态
RECEIPT_RETURNED = "已回包"

VOUCHER_STATUSES = ["待领出", "已领出", "已送审", "审批驳回", "已批准", "已到账", "已作废"]
CLAIMABLE_STATUSES = {"待领出"}
SUBMITTABLE_STATUSES = {"已领出", "审批驳回"}
APPROVABLE_STATUSES = {"已送审"}

TARGET_PROJECT_CODE = "EN-831"
TARGET_PHASE_NAME = "一期"
SEED_CHECK_NO = "CH-779"


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def money(value: Any) -> float:
    """把金额规整为万元浮点数；非法值按 0 处理。"""
    if value is None or value == "":
        return 0.0
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return 0.0


def yuan(value_wan: float) -> int:
    """万元 → 元（整数），用于接口同时给出元口径。"""
    return int(round(money(value_wan) * 10000))


def phase_key(project_code: Any, phase_name: Any) -> tuple[str, str]:
    return str(project_code or "").strip(), str(phase_name or "").strip()


def same_phase(row: dict[str, Any], project_code: str, phase_name: str) -> bool:
    return phase_key(row.get("工程编号"), row.get("期次")) == (project_code, phase_name)


class FundPhaseBoardService:
    """分期资金看板聚合与拨付凭单工作流。"""

    # ── 基础读取 ──────────────────────────────────────────────────────
    def phases(self) -> list[dict[str, Any]]:
        return store.rows("engineering_phase")

    def vouchers(self) -> list[dict[str, Any]]:
        return store.rows("fund_voucher")

    def receipts(self) -> list[dict[str, Any]]:
        return store.rows("bank_receipt")

    def checks(self) -> list[dict[str, Any]]:
        return store.rows("fund_check")

    def events(self) -> list[dict[str, Any]]:
        return store.rows("fund_event")

    def find_phase(self, project_code: str, phase_name: str) -> dict[str, Any] | None:
        return next(
            (p for p in self.phases() if same_phase(p, project_code, phase_name)),
            None,
        )

    def find_phase_by_id(self, phase_id: int) -> dict[str, Any] | None:
        return next((p for p in self.phases() if int(p.get("id", 0)) == int(phase_id)), None)

    def find_voucher(self, voucher_no: str) -> dict[str, Any] | None:
        return next(
            (v for v in self.vouchers() if str(v.get("凭单编号", "")) == str(voucher_no)),
            None,
        )

    def find_check(self, check_no: str) -> dict[str, Any] | None:
        return next(
            (c for c in self.checks() if str(c.get("核验编号", "")) == str(check_no)),
            None,
        )

    # ── 序号与事件 ───────────────────────────────────────────────────
    def _next_sequence(self, name: str, prefix: str, width: int) -> str:
        """从 fund_sequence 取号并自增，返回如 FP-409 / CH-780。"""
        with store.edit("fund_sequence") as rows:
            seq_row = next((r for r in rows if r.get("名称") == name), None)
            if seq_row is None:
                seq_row = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
                           "名称": name, "当前序号": 0}
                rows.append(seq_row)
            seq = int(seq_row.get("当前序号", 0)) + 1
            seq_row["当前序号"] = seq
        return f"{prefix}-{seq:0{width}d}" if width else f"{prefix}{seq}"

    def _append_event(
        self,
        *,
        action: str,
        actor: str,
        voucher_no: str = "",
        project_code: str = "",
        phase_name: str = "",
        amount: float = 0.0,
        detail: str = "",
        occupied_after: float | None = None,
        available_after: float | None = None,
        arrears_after: float | None = None,
        at: str | None = None,
    ) -> dict[str, Any]:
        with store.edit("fund_event") as rows:
            event_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            seq = max((int(r.get("事件序号", 0)) for r in rows), default=0) + 1
            event = {
                "id": event_id,
                "事件序号": seq,
                "时间": at or now_text(),
                "动作": action,
                "操作人": actor,
                "凭单编号": voucher_no,
                "工程编号": project_code,
                "期次": phase_name,
                "金额": money(amount),
                "说明": detail,
                "批准后占用合计": money(occupied_after) if occupied_after is not None else None,
                "可再批准额度": money(available_after) if available_after is not None else None,
                "工程尚欠": money(arrears_after) if arrears_after is not None else None,
            }
            rows.append(event)
        return event

    def _append_check(self, check: dict[str, Any]) -> dict[str, Any]:
        with store.edit("fund_check") as rows:
            check["id"] = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            rows.append(check)
        return check

    # ── 核心汇总：按治理期次核对 ─────────────────────────────────────
    def summarize_phase(
        self,
        phase: dict[str, Any],
        *,
        vouchers: list[dict[str, Any]] | None = None,
        receipts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        pc, pn = phase_key(phase.get("工程编号"), phase.get("期次"))
        vs = vouchers if vouchers is not None else self.vouchers()
        rs = receipts if receipts is not None else self.receipts()

        phase_vouchers = [v for v in vs if same_phase(v, pc, pn)]
        phase_receipts = [
            r for r in rs
            if same_phase(r, pc, pn) and r.get("回执状态") == RECEIPT_RETURNED
        ]

        cap = money(phase.get("核签额度"))
        received = round(sum(money(r.get("金额")) for r in phase_receipts), 2)

        occupied_vouchers = [v for v in phase_vouchers if v.get("status") in OCCUPY_STATUSES]
        occupied_total = round(
            sum(money(v.get("批准金额") or v.get("申请金额")) for v in occupied_vouchers), 2
        )

        # 已批准但银行回执未回包 = 已批准未到账（在途）
        in_transit_vouchers = [v for v in phase_vouchers if v.get("status") == "已批准"]
        approved_pending = round(
            sum(money(v.get("批准金额") or v.get("申请金额")) for v in in_transit_vouchers), 2
        )

        submitted_vouchers = [v for v in phase_vouchers if v.get("status") == "已送审"]
        submitted_total = round(sum(money(v.get("申请金额")) for v in submitted_vouchers), 2)

        available = round(cap - occupied_total, 2)
        arrears = round(cap - received, 2)

        voucher_views = [self._voucher_view(v) for v in sorted(phase_vouchers, key=lambda x: int(x.get("id", 0)))]
        receipt_views = [dict(r) for r in sorted(phase_receipts, key=lambda x: int(x.get("id", 0)))]

        occupancy = [
            {
                "凭单编号": v.get("凭单编号"),
                "金额": money(v.get("批准金额") or v.get("申请金额")),
                "状态": v.get("status"),
                "经办人": v.get("经办人"),
                "领出人": v.get("领出人"),
                "批准时间": v.get("批准时间"),
                "回执状态": v.get("回执状态"),
                "银行回执号": v.get("银行回执号"),
                "占用类型": (
                    "已批准未到账（在途，银行未回包）"
                    if v.get("status") == "已批准"
                    else "已到账占用"
                ),
            }
            for v in occupied_vouchers
        ]

        return {
            "phase_id": phase.get("id"),
            "工程编号": pc,
            "工程名称": phase.get("工程名称"),
            "期次": pn,
            "期次编号": phase.get("期次编号"),
            "核签日期": phase.get("核签日期"),
            "核签人": phase.get("核签人"),
            "金额单位": AMOUNT_UNIT,
            "核签额度": cap,
            "核签额度_元": yuan(cap),
            "已到款金额": received,
            "已到款金额_元": yuan(received),
            "已批准未到账金额": approved_pending,
            "已批准未到账金额_元": yuan(approved_pending),
            "已批准占用金额": occupied_total,
            "已批准占用金额_元": yuan(occupied_total),
            "已送审未批准金额": submitted_total,
            "可再批准额度": available,
            "可再批准额度_元": yuan(available),
            "工程尚欠金额": arrears,
            "工程尚欠金额_元": yuan(arrears),
            "本期有效拨付总额": occupied_total,
            "额度是否越界": occupied_total > cap + 1e-9,
            "凭证": voucher_views,
            "回执": receipt_views,
            "占用明细": occupancy,
            "在途凭单": [o for o in occupancy if o["状态"] == "已批准"],
        }

    def _voucher_view(self, v: dict[str, Any]) -> dict[str, Any]:
        """凭单对外视图：原始字段 + 规范化英文别名 + 冻结快照。"""
        view = dict(v)
        view.update({
            "voucher_no": v.get("凭单编号"),
            "project_code": v.get("工程编号"),
            "project_name": v.get("工程名称"),
            "phase_name": v.get("期次"),
            "amount": money(v.get("申请金额")),
            "approved_amount": money(v.get("批准金额")),
            "received_amount": money(v.get("到账金额")),
            "frozen": {
                "核签期次": v.get("核签期次"),
                "工程编号": v.get("工程编号"),
                "期次": v.get("期次"),
                "金额": money(v.get("凭单金额")),
                "当时欠款": money(v.get("当时欠款")),
            },
        })
        return view

    def isolation_report(self, target: dict[str, Any]) -> list[dict[str, Any]]:
        """列出与目标期次同名或同工程但期次不同、被严格排除的到款/凭单。"""
        pc, pn = target["工程编号"], target["期次"]
        name = target.get("工程名称")
        traps: list[dict[str, Any]] = []
        for p in self.phases():
            ppc, ppn = phase_key(p.get("工程编号"), p.get("期次"))
            if (ppc, ppn) == (pc, pn):
                continue
            same_name = str(p.get("工程名称") or "") == str(name or "")
            same_project = ppc == pc
            if not (same_name or same_project):
                continue
            summary = self.summarize_phase(p)
            reason = []
            if same_name and not same_project:
                reason.append(f"同名工程但工程编号不同（{ppc}≠{pc}）")
            if same_project and ppn != pn:
                reason.append(f"同一工程的另一治理期次（{ppn}≠{pn}）")
            traps.append({
                "工程编号": ppc,
                "工程名称": p.get("工程名称"),
                "期次": ppn,
                "核签额度": summary["核签额度"],
                "被排除到款金额": summary["已到款金额"],
                "被排除在途金额": summary["已批准未到账金额"],
                "排除原因": "；".join(reason),
                "核对结论": "不计入目标期次已到款30万",
            })
        return traps

    def dashboard(
        self,
        project_code: str | None = None,
        phase_name: str | None = None,
    ) -> dict[str, Any]:
        phases = [self.summarize_phase(p) for p in self.phases()]
        target: dict[str, Any] | None = None
        if project_code and phase_name:
            target = next(
                (s for s in phases if s["工程编号"] == project_code and s["期次"] == phase_name),
                None,
            )
        if target is None:
            target = next(
                (s for s in phases if s["工程编号"] == TARGET_PROJECT_CODE and s["期次"] == TARGET_PHASE_NAME),
                phases[0] if phases else None,
            )
        ch779 = self.find_check(SEED_CHECK_NO)
        return {
            "ok": True,
            "generated_at": now_text(),
            "amount_unit": AMOUNT_UNIT,
            "strict_key": ["工程编号", "期次"],
            "phases": phases,
            "target": target,
            "isolation_traps": self.isolation_report(target) if target else [],
            "seed_check": ch779,
            "checks": list(reversed(self.checks())),
            "events": list(reversed(self.events())),
            "vouchers": [self._voucher_view(v) for v in sorted(self.vouchers(), key=lambda x: int(x.get("id", 0)))],
            "receipts": list(reversed(self.receipts())),
        }

    # ── 批准前额度核验（不落库也可调用） ─────────────────────────────
    def evaluate_gate(
        self,
        phase_summary: dict[str, Any],
        *,
        requested: float,
        voucher: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """返回额度闸门判定与结构化超额原因。"""
        cap = phase_summary["核签额度"]
        occupied = phase_summary["已批准占用金额"]
        available = phase_summary["可再批准额度"]
        requested = money(requested)
        passed = requested <= available + 1e-9 and requested > 0

        blockers: list[dict[str, Any]] = []
        cause_codes: list[str] = []

        # 占用明细逐笔给出，区分「其他凭单新增占用」与「银行尚未回包的在途占用」。
        voucher_created_at = str((voucher or {}).get("制单时间") or "")
        voucher_id = int((voucher or {}).get("id", 0) or 0)
        other_occupants: list[dict[str, Any]] = []
        for occ in phase_summary["占用明细"]:
            code = occ["凭单编号"]
            is_self = voucher is not None and code == voucher.get("凭单编号")
            if is_self:
                continue
            item = {
                "code": "OCCUPYING_VOUCHER",
                "凭单编号": code,
                "金额": occ["金额"],
                "状态": occ["状态"],
                "经办人": occ.get("经办人"),
                "批准时间": occ.get("批准时间"),
                "回执状态": occ.get("回执状态"),
                "银行回执号": occ.get("银行回执号"),
            }
            blockers.append(item)
            # 晚于本凭单制单/领出后才获批的凭单，属于「其他凭单抢先占用」
            approved_at = str(occ.get("批准时间") or "")
            occ_voucher = self.find_voucher(code) or {}
            occ_id = int(occ_voucher.get("id", 0) or 0)
            if voucher is not None and (occ_id > voucher_id or (approved_at and approved_at > voucher_created_at)):
                other_occupants.append(item)
            if occ.get("状态") == "已批准" and occ.get("回执状态") != RECEIPT_RETURNED:
                cause_codes.append("BANK_RECEIPT_PENDING")
                item["cause"] = "BANK_RECEIPT_PENDING"
                item["message"] = (
                    f"{code} 的 {occ['金额']:.0f}万已批准在途，银行回执尚未回包，"
                    "按规则仍计入本期批准占用"
                )
            else:
                item["cause"] = "SETTLED_OCCUPATION"
                item["message"] = f"{code} 的 {occ['金额']:.0f}万已到账/已批准，构成基线占用"

        for item in other_occupants:
            if "OTHER_VOUCHER_OCCUPATION" not in cause_codes:
                cause_codes.insert(0, "OTHER_VOUCHER_OCCUPATION")
            item["cause"] = "OTHER_VOUCHER_OCCUPATION"
            item["message"] = (
                f"其他经办人凭单 {item['凭单编号']}（{item.get('经办人') or '经办人'}，"
                f"{item['金额']:.0f}万）在本凭单送审前已批准，抢先占用了可再批准额度"
            )

        shortfall = round(requested - available, 2) if requested > available else 0.0
        if not passed and requested > 0:
            primary = "OTHER_VOUCHER_OCCUPATION" if other_occupants else (
                "BANK_RECEIPT_PENDING" if "BANK_RECEIPT_PENDING" in cause_codes else "QUOTA_CAP"
            )
            cause_codes.insert(0, "QUOTA_EXCEEDED")
            if primary not in cause_codes:
                cause_codes.append(primary)
            other_sum = round(sum(money(b["金额"]) for b in other_occupants), 2)
            bank_pending_sum = phase_summary["已批准未到账金额"]
            message = (
                f"审批未通过：{voucher.get('凭单编号') if voucher else '凭单'} 申请 {requested:.0f}万，"
                f"超过 {phase_summary['工程编号']} {phase_summary['期次']} 可再批准额度 {available:.0f}万"
                f"（核签 {cap:.0f}万，已批准占用 {occupied:.0f}万，缺口 {shortfall:.0f}万）。"
            )
            reasons = []
            if other_occupants:
                codes = "、".join(f"{b['凭单编号']}({b.get('经办人') or '经办人'} {b['金额']:.0f}万)" for b in other_occupants)
                reasons.append(f"其他凭单占用：{codes} 先于本单获批，新增占用合计 {other_sum:.0f}万")
            if bank_pending_sum > 0:
                reasons.append(
                    f"银行尚未回包：本期在途已批准未到账 {bank_pending_sum:.0f}万"
                    f"（{ '、'.join(o['凭单编号'] for o in phase_summary['在途凭单']) }）仍占额度"
                )
            if not reasons:
                reasons.append("本期核签额度已被既有凭单占满")
            message += " " + "；".join(reasons) + "。"
            advice = (
                f"本单需重核：可将申请金额改报至不超过 {available:.0f}万 后重新送审；"
                "银行回执补报只更新到款与工程尚欠，不释放已批准占用额度。"
            )
            return {
                "passed": False,
                "code": "QUOTA_EXCEEDED",
                "primary_cause": primary,
                "cause_codes": list(dict.fromkeys(cause_codes)),
                "message": message,
                "advice": advice,
                "requested_amount": requested,
                "cap_amount": cap,
                "occupied_amount": occupied,
                "available_amount": available,
                "shortfall_amount": shortfall,
                "other_voucher_occupants": other_occupants,
                "bank_pending_amount": bank_pending_sum,
                "blockers": blockers,
            }

        if requested <= 0:
            return {
                "passed": False,
                "code": "AMOUNT_MISSING",
                "primary_cause": "AMOUNT_MISSING",
                "cause_codes": ["AMOUNT_MISSING"],
                "message": "凭单未填写有效的申请金额，无法核验额度",
                "advice": "请在送审时填写大于0的申请金额",
                "requested_amount": 0,
                "cap_amount": cap,
                "occupied_amount": occupied,
                "available_amount": available,
                "shortfall_amount": 0,
                "blockers": blockers,
            }

        return {
            "passed": True,
            "code": "OK",
            "primary_cause": None,
            "cause_codes": [],
            "message": (
                f"额度核验通过：{phase_summary['工程编号']} {phase_summary['期次']} "
                f"核签 {cap:.0f}万，已批准占用 {occupied:.0f}万，可再批准 {available:.0f}万；"
                f"本单申请 {requested:.0f}万，批准后有效拨付 {round(occupied + requested, 2):.0f}万、"
                f"剩余额度 {round(available - requested, 2):.0f}万，未越过核签上限。"
            ),
            "advice": "",
            "requested_amount": requested,
            "cap_amount": cap,
            "occupied_amount": occupied,
            "available_amount": available,
            "shortfall_amount": 0,
            "blockers": blockers,
        }

    def _check_record(
        self,
        *,
        check_no: str,
        phase_summary: dict[str, Any],
        voucher: dict[str, Any],
        gate: dict[str, Any],
        actor: str,
    ) -> dict[str, Any]:
        return {
            "status": "核验通过" if gate["passed"] else "核验未过",
            "pending": gate["passed"],
            "abnormal": not gate["passed"],
            "核验编号": check_no,
            "核验类型": "下一笔拨付凭单批准前额度核验",
            "工程编号": phase_summary["工程编号"],
            "工程名称": phase_summary["工程名称"],
            "期次": phase_summary["期次"],
            "期次编号": phase_summary.get("期次编号"),
            "凭单编号": voucher.get("凭单编号"),
            "申请金额": money(voucher.get("申请金额")),
            "金额单位": AMOUNT_UNIT,
            "核签额度": phase_summary["核签额度"],
            "已到款金额": phase_summary["已到款金额"],
            "已批准未到账金额": phase_summary["已批准未到账金额"],
            "已批准占用金额": phase_summary["已批准占用金额"],
            "可再批准额度": phase_summary["可再批准额度"],
            "实际可办额度": gate["available_amount"],
            "本次申请金额": gate["requested_amount"],
            "本次申请可办": gate["passed"],
            "批准后有效拨付": round(phase_summary["已批准占用金额"] + gate["requested_amount"], 2),
            "批准后剩余额度": round(gate["available_amount"] - gate["requested_amount"], 2) if gate["passed"] else None,
            "在途占用明细": phase_summary["在途凭单"],
            "核验结论": "可办理" if gate["passed"] else "超额不予批准",
            "核验说明": gate["message"] + ((" " + gate["advice"]) if gate.get("advice") else ""),
            "超额原因": {k: gate[k] for k in ("primary_cause", "cause_codes", "shortfall_amount", "blockers")} if not gate["passed"] else None,
            "核验人": actor,
            "核验时间": now_text(),
        }

    # ── 工作流：生成 / 领出 / 提交 / 预检 / 批准 / 回执 ───────────────
    def generate_next(
        self,
        *,
        project_code: str = TARGET_PROJECT_CODE,
        phase_name: str = TARGET_PHASE_NAME,
        phase_id: int | None = None,
        actor: str = "看板",
    ) -> dict[str, Any]:
        phase = self.find_phase_by_id(phase_id) if phase_id is not None else self.find_phase(project_code, phase_name)
        if phase is None:
            return {"ok": False, "message": f"治理期次不存在：{project_code} {phase_name}"}
        pc, pn = phase_key(phase.get("工程编号"), phase.get("期次"))
        # 已有「待领出」的下一笔凭单则直接返回，避免重复生成
        existing = next(
            (v for v in self.vouchers()
             if same_phase(v, pc, pn) and v.get("status") == "待领出"),
            None,
        )
        if existing is not None:
            summary = self.summarize_phase(phase)
            return {
                "ok": True,
                "message": f"下一笔拨付凭单 {existing['凭单编号']} 已在看板待领出",
                "voucher": self._voucher_view(existing),
                "board": summary,
                "generated": False,
            }

        summary = self.summarize_phase(phase)
        voucher_no = self._next_sequence("voucher", "FP-", 0)
        frozen_arrears = summary["工程尚欠金额"]
        with store.edit("fund_voucher") as rows:
            new_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            voucher = {
                "id": new_id,
                "status": "待领出", "pending": True, "abnormal": False,
                "凭单编号": voucher_no, "凭单类型": "治理期次拨付凭单",
                "工程编号": pc, "工程名称": phase.get("工程名称"),
                "期次": pn, "期次编号": phase.get("期次编号"),
                "申请金额": None, "建议申请额度": summary["可再批准额度"],
                "批准金额": 0.0, "到账金额": 0.0, "金额单位": AMOUNT_UNIT,
                "经办人": "", "领出人": "", "审批人": "",
                "制单日期": now_text()[:10], "制单时间": now_text(),
                "领出时间": "", "送审时间": "", "批准时间": "", "到账时间": "",
                "银行回执号": "", "回执状态": "未回包",
                "核签期次": f"{pc} / {pn}", "凭单金额": None, "当时欠款": frozen_arrears,
                "快照说明": "看板生成时冻结核签期次与当时欠款；金额以送审填写为准，回执补报不改写",
                "来源": "看板生成", "备注说明": f"看板按 {pc} {pn} 生成的下一笔拨付凭单，当前可再批准 {summary['可再批准额度']:.0f}万",
            }
            rows.append(voucher)
        self._append_event(
            action="生成下一笔凭单", actor=actor, voucher_no=voucher_no,
            project_code=pc, phase_name=pn, amount=0,
            detail=f"看板为 {pc} {pn} 生成下一笔拨付凭单 {voucher_no}（建议额度 {summary['可再批准额度']:.0f}万），待财务领出",
            occupied_after=summary["已批准占用金额"],
            available_after=summary["可再批准额度"], arrears_after=summary["工程尚欠金额"],
        )
        return {
            "ok": True,
            "message": f"已生成下一笔拨付凭单 {voucher_no}（{pc} {pn}）",
            "voucher": self._voucher_view(self.find_voucher(voucher_no)),
            "board": self.summarize_phase(phase),
            "generated": True,
        }

    def create_application(
        self,
        *,
        project_code: str,
        phase_name: str,
        amount: float,
        actor: str,
        handler: str | None = None,
        remark: str | None = None,
        submit: bool = True,
    ) -> dict[str, Any]:
        phase = self.find_phase(project_code, phase_name)
        if phase is None:
            return {"ok": False, "message": f"治理期次不存在：{project_code} {phase_name}；凭单必须关联有效治理期次"}
        requested = money(amount)
        if requested <= 0:
            return {"ok": False, "message": "申请金额必须大于0（单位：万元）"}
        pc, pn = phase_key(phase.get("工程编号"), phase.get("期次"))
        summary = self.summarize_phase(phase)
        voucher_no = self._next_sequence("voucher", "FP-", 0)
        at = now_text()
        with store.edit("fund_voucher") as rows:
            new_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            voucher = {
                "id": new_id,
                "status": "已送审" if submit else "已领出",
                "pending": True, "abnormal": False,
                "凭单编号": voucher_no, "凭单类型": "治理期次拨付凭单",
                "工程编号": pc, "工程名称": phase.get("工程名称"),
                "期次": pn, "期次编号": phase.get("期次编号"),
                "申请金额": requested, "批准金额": 0.0, "到账金额": 0.0, "金额单位": AMOUNT_UNIT,
                "经办人": handler or actor, "领出人": actor, "审批人": "",
                "制单日期": at[:10], "制单时间": at,
                "领出时间": at,
                "送审时间": at if submit else "",
                "批准时间": "", "到账时间": "",
                "银行回执号": "", "回执状态": "未回包",
                "核签期次": f"{pc} / {pn}", "凭单金额": requested,
                "当时欠款": summary["工程尚欠金额"],
                "快照说明": "提交时冻结核签期次、申请金额与当时欠款；后续银行回执补报不得改写",
                "来源": "经办人提交", "备注说明": remark or f"{actor} 同一期次提交的拨付申请 {requested:.0f}万",
            }
            rows.append(voucher)
        self._append_event(
            action="提交申请" if submit else "登记凭单", actor=actor,
            voucher_no=voucher_no, project_code=pc, phase_name=pn, amount=requested,
            detail=f"{actor} 就 {pc} {pn} 提交凭单 {voucher_no}，申请 {requested:.0f}万"
                   + ("（已进入审批，批准前不占用额度）" if submit else "（草稿/已领出）"),
            occupied_after=summary["已批准占用金额"],
            available_after=summary["可再批准额度"], arrears_after=summary["工程尚欠金额"],
            at=at,
        )
        gate = self.evaluate_gate(summary, requested=requested)
        return {
            "ok": True,
            "message": f"凭单 {voucher_no} 已{'提交送审' if submit else '登记'}：{pc} {pn} 申请 {requested:.0f}万",
            "voucher": self._voucher_view(self.find_voucher(voucher_no)),
            "precheck": gate,
            "board": self.summarize_phase(phase),
        }

    def claim(self, voucher_no: str, actor: str) -> dict[str, Any]:
        voucher = self.find_voucher(voucher_no)
        if voucher is None:
            return {"ok": False, "message": f"拨付凭单 {voucher_no} 不存在"}
        with store.edit("fund_voucher") as rows:
            v = next((r for r in rows if str(r.get("凭单编号")) == str(voucher_no)), None)
            if v is None:
                return {"ok": False, "message": f"拨付凭单 {voucher_no} 不存在"}
            status = v.get("status")
            claimant = str(v.get("领出人") or "")
            if status == "待领出":
                v["status"] = "已领出"
                v["领出人"] = actor
                v["经办人"] = v.get("经办人") or actor
                v["领出时间"] = now_text()
            elif status == "已领出" and claimant == actor:
                return {"ok": True, "message": f"{actor} 已领出 {voucher_no}（幂等）",
                        "voucher": self._voucher_view(v), "board": self._board_of(v)}
            elif claimant and claimant != actor and status in {"已领出", "已送审", "审批驳回"}:
                return {"ok": False, "message": f"凭单 {voucher_no} 已由 {claimant} 领出，{actor} 不能重复领出"}
            else:
                return {"ok": False, "message": f"凭单 {voucher_no} 当前状态「{status}」，不可领出"}
            changed = dict(v)
        self._append_event(
            action="领出凭单", actor=actor, voucher_no=voucher_no,
            project_code=changed.get("工程编号", ""), phase_name=changed.get("期次", ""),
            amount=money(changed.get("申请金额")),
            detail=f"{actor} 从分期资金看板领出 {voucher_no}，准备申请 {money(changed.get('申请金额')):.0f}万；领出暂不送审、不占用额度",
        )
        return {"ok": True, "message": f"{actor} 已领出 {voucher_no}，可填写金额后送审",
                "voucher": self._voucher_view(self.find_voucher(voucher_no)),
                "board": self._board_of(self.find_voucher(voucher_no))}

    def submit(
        self,
        voucher_no: str,
        actor: str,
        amount: float | None = None,
    ) -> dict[str, Any]:
        voucher = self.find_voucher(voucher_no)
        if voucher is None:
            return {"ok": False, "message": f"拨付凭单 {voucher_no} 不存在"}
        with store.edit("fund_voucher") as rows:
            v = next((r for r in rows if str(r.get("凭单编号")) == str(voucher_no)), None)
            if v is None:
                return {"ok": False, "message": f"拨付凭单 {voucher_no} 不存在"}
            if v.get("status") not in SUBMITTABLE_STATUSES:
                return {"ok": False,
                        "message": f"凭单 {voucher_no} 当前状态「{v.get('status')}」，只有已领出/审批驳回的凭单可送审"}
            if amount is not None:
                requested = money(amount)
                if requested <= 0:
                    return {"ok": False, "message": "送审金额必须大于0"}
                v["申请金额"] = requested
            requested = money(v.get("申请金额"))
            if requested <= 0:
                return {"ok": False, "message": "凭单尚未填写申请金额，无法送审"}
            v["status"] = "已送审"
            v["送审时间"] = now_text()
            v["pending"] = True
            v["abnormal"] = False
            changed = dict(v)
        phase = self.find_phase(changed.get("工程编号", ""), changed.get("期次", ""))
        summary = self.summarize_phase(phase) if phase else None
        self._append_event(
            action="送审", actor=actor, voucher_no=voucher_no,
            project_code=changed.get("工程编号", ""), phase_name=changed.get("期次", ""),
            amount=requested,
            detail=f"{actor} 将 {voucher_no} 送审，申请 {requested:.0f}万；批准前不占用额度",
            occupied_after=summary["已批准占用金额"] if summary else None,
            available_after=summary["可再批准额度"] if summary else None,
            arrears_after=summary["工程尚欠金额"] if summary else None,
        )
        return {"ok": True, "message": f"{voucher_no} 已送审（{requested:.0f}万），等待批准前额度核验",
                "voucher": self._voucher_view(self.find_voucher(voucher_no)),
                "precheck": self.evaluate_gate(summary, requested=requested, voucher=self.find_voucher(voucher_no)) if summary else None,
                "board": summary}

    def precheck(self, voucher_no: str, actor: str = "额度核验", *, persist: bool = False) -> dict[str, Any]:
        voucher = self.find_voucher(voucher_no)
        if voucher is None:
            return {"ok": False, "message": f"拨付凭单 {voucher_no} 不存在"}
        phase = self.find_phase(voucher.get("工程编号", ""), voucher.get("期次", ""))
        if phase is None:
            return {"ok": False, "message": f"凭单 {voucher_no} 未关联有效治理期次"}
        summary = self.summarize_phase(phase)
        gate = self.evaluate_gate(summary, requested=money(voucher.get("申请金额")), voucher=voucher)
        check = None
        if persist:
            check_no = self._next_sequence("check", "CH-", 0)
            check = self._append_check(self._check_record(
                check_no=check_no, phase_summary=summary, voucher=voucher, gate=gate, actor=actor))
            with store.edit("fund_voucher") as rows:
                v = next((r for r in rows if str(r.get("凭单编号")) == str(voucher_no)), None)
                if v is not None:
                    v["最近核验编号"] = check_no
                    v["最近核验结果"] = "通过" if gate["passed"] else "未过"
        return {"ok": True, "voucher_no": voucher_no, "check": check, "gate": gate,
                "board": summary, "seed_check": self.find_check(SEED_CHECK_NO)}

    def approve(self, voucher_no: str, actor: str = "资金审批岗") -> dict[str, Any]:
        voucher = self.find_voucher(voucher_no)
        if voucher is None:
            return {"ok": False, "message": f"拨付凭单 {voucher_no} 不存在"}
        phase = self.find_phase(voucher.get("工程编号", ""), voucher.get("期次", ""))
        if phase is None:
            return {"ok": False, "message": f"凭单 {voucher_no} 未关联有效治理期次，无法核验期次与额度"}

        # 核验单号在写事务外分配，避免跨模块嵌套写事务争用 SQLite 写锁。
        check_no = self._next_sequence("check", "CH-", 0)
        outcome: dict[str, Any] = {}
        check_payload: dict[str, Any] | None = None

        # 在凭单写事务内重读并判定，BEGIN IMMEDIATE 保证并发顺序下额度不被双占。
        with store.edit("fund_voucher") as rows:
            v = next((r for r in rows if str(r.get("凭单编号")) == str(voucher_no)), None)
            if v is None:
                return {"ok": False, "message": f"拨付凭单 {voucher_no} 不存在"}
            if v.get("status") not in APPROVABLE_STATUSES:
                return {"ok": False,
                        "message": f"凭单 {voucher_no} 当前状态「{v.get('status')}」，不可批准（需先送审）"}
            # 同一事务快照内聚合本模块全部凭单；回执表走同一连接读
            summary = self.summarize_phase(phase, vouchers=rows, receipts=self.receipts())
            requested = money(v.get("申请金额"))
            gate = self.evaluate_gate(summary, requested=requested, voucher=v)
            check_payload = self._check_record(
                check_no=check_no, phase_summary=summary, voucher=dict(v), gate=gate, actor=actor)

            if not gate["passed"]:
                v["status"] = "审批驳回"
                v["abnormal"] = True
                v["pending"] = True
                v["最近核验编号"] = check_no
                v["最近核验结果"] = "未过"
                v["审批意见"] = gate["message"]
                v["超额原因"] = {
                    "code": gate["code"],
                    "primary_cause": gate["primary_cause"],
                    "cause_codes": gate["cause_codes"],
                    "shortfall_amount": gate["shortfall_amount"],
                    "available_amount": gate["available_amount"],
                    "blockers": gate["blockers"],
                }
                outcome = {
                    "ok": False,
                    "message": gate["message"],
                    "advice": gate["advice"],
                    "failure": gate,
                    "check_no": check_no,
                    "voucher": self._voucher_view(dict(v)),
                    "board": summary,
                }
            else:
                v["status"] = "已批准"
                v["批准金额"] = requested
                v["审批人"] = actor
                v["批准时间"] = now_text()
                v["pending"] = True  # 等待银行回执
                v["abnormal"] = False
                v["最近核验编号"] = check_no
                v["最近核验结果"] = "通过"
                v["审批意见"] = gate["message"]
                v.pop("超额原因", None)
                outcome = {
                    "ok": True,
                    "message": gate["message"],
                    "check_no": check_no,
                    "voucher": self._voucher_view(dict(v)),
                    "board": summary,
                }

        # 事务提交后再落核验单与事件台账（各自独立短事务）
        check = self._append_check(check_payload)
        outcome["check"] = check
        final_voucher = self.find_voucher(voucher_no)
        final_summary = self.summarize_phase(phase)
        if outcome["ok"]:
            self._append_event(
                action="批准凭单", actor=actor, voucher_no=voucher_no,
                project_code=phase.get("工程编号", ""), phase_name=phase.get("期次", ""),
                amount=money(final_voucher.get("批准金额")),
                detail=f"{actor} 批准 {voucher_no} {money(final_voucher.get('批准金额')):.0f}万"
                       f"（核验单 {outcome['check']['核验编号']}），本期有效拨付累计 "
                       f"{final_summary['本期有效拨付总额']:.0f}万，未越过核签 {final_summary['核签额度']:.0f}万",
                occupied_after=final_summary["已批准占用金额"],
                available_after=final_summary["可再批准额度"],
                arrears_after=final_summary["工程尚欠金额"],
            )
        else:
            self._append_event(
                action="审批驳回", actor=actor, voucher_no=voucher_no,
                project_code=phase.get("工程编号", ""), phase_name=phase.get("期次", ""),
                amount=money(final_voucher.get("申请金额")),
                detail=f"{voucher_no} 超额送审被驳回（核验单 {outcome['check']['核验编号']}）："
                       + outcome["message"],
                occupied_after=final_summary["已批准占用金额"],
                available_after=final_summary["可再批准额度"],
                arrears_after=final_summary["工程尚欠金额"],
            )
        outcome["voucher"] = self._voucher_view(final_voucher)
        outcome["board"] = final_summary
        outcome["events"] = self.events()[-10:]
        return outcome

    def report_receipt(
        self,
        voucher_no: str,
        *,
        amount: float | None = None,
        receipt_no: str | None = None,
        actor: str = "银行回执补报",
        at: str | None = None,
    ) -> dict[str, Any]:
        voucher = self.find_voucher(voucher_no)
        if voucher is None:
            return {"ok": False, "message": f"拨付凭单 {voucher_no} 不存在"}
        if voucher.get("回执状态") == RECEIPT_RETURNED and money(voucher.get("到账金额")) >= money(voucher.get("批准金额")):
            return {"ok": True, "message": f"{voucher_no} 的银行回执已回包，重复补报幂等忽略",
                    "voucher": self._voucher_view(voucher), "board": self._board_of(voucher), "duplicate": True}

        remaining = round(money(voucher.get("批准金额")) - money(voucher.get("到账金额")), 2)
        report_amount = money(amount) if amount is not None else remaining
        if report_amount <= 0:
            return {"ok": False, "message": f"{voucher_no} 没有待回包金额"}
        report_at = at or now_text()
        if not receipt_no:
            seq = self._next_sequence("receipt", "BK-", 0)
            # 序列形如 BK-408（宽度0时无前导填充）；统一加日期段便于阅读
            receipt_no = f"BK-{report_at[:10].replace('-', '')}-{seq.split('-')[-1]}"

        frozen_before = {
            "核签期次": voucher.get("核签期次"),
            "凭单金额": money(voucher.get("凭单金额")),
            "当时欠款": money(voucher.get("当时欠款")),
        }

        with store.edit("fund_voucher") as rows:
            v = next((r for r in rows if str(r.get("凭单编号")) == str(voucher_no)), None)
            if v is None:
                return {"ok": False, "message": f"拨付凭单 {voucher_no} 不存在"}
            new_received = round(money(v.get("到账金额")) + report_amount, 2)
            v["到账金额"] = new_received
            v["银行回执号"] = receipt_no
            v["回执状态"] = RECEIPT_RETURNED
            if new_received + 1e-9 >= money(v.get("批准金额")):
                v["status"] = "已到账"
                v["到账时间"] = report_at
                v["pending"] = False
            # 显式保证冻结字段不被回执流程改写
            v["核签期次"] = frozen_before["核签期次"]
            v["凭单金额"] = frozen_before["凭单金额"]
            v["当时欠款"] = frozen_before["当时欠款"]
            changed = dict(v)

        with store.edit("bank_receipt") as rows:
            receipt_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            rows.append({
                "id": receipt_id,
                "回执编号": receipt_no,
                "凭单编号": voucher_no,
                "工程编号": changed.get("工程编号"),
                "工程名称": changed.get("工程名称"),
                "期次": changed.get("期次"),
                "金额": report_amount,
                "金额单位": AMOUNT_UNIT,
                "回执状态": RECEIPT_RETURNED,
                "回包时间": report_at,
                "报送人": actor,
                "备注说明": f"银行回执补报：{voucher_no} 到账 {report_amount:.0f}万；不改变凭单冻结的期次/金额/当时欠款",
            })

        phase = self.find_phase(changed.get("工程编号", ""), changed.get("期次", ""))
        summary = self.summarize_phase(phase) if phase else None
        frozen_after = {
            "核签期次": self.find_voucher(voucher_no).get("核签期次"),
            "凭单金额": money(self.find_voucher(voucher_no).get("凭单金额")),
            "当时欠款": money(self.find_voucher(voucher_no).get("当时欠款")),
        }
        intact = frozen_before == frozen_after
        self._append_event(
            action="银行回执回包", actor=actor, voucher_no=voucher_no,
            project_code=changed.get("工程编号", ""), phase_name=changed.get("期次", ""),
            amount=report_amount,
            detail=f"补报银行回执 {receipt_no}：{voucher_no} 到账 {report_amount:.0f}万；"
                   f"本期已到款 {summary['已到款金额']:.0f}万，工程尚欠 {summary['工程尚欠金额']:.0f}万"
                   f"（凭单冻结当时欠款仍为 {frozen_after['当时欠款']:.0f}万，未被改写）",
            occupied_after=summary["已批准占用金额"] if summary else None,
            available_after=summary["可再批准额度"] if summary else None,
            arrears_after=summary["工程尚欠金额"] if summary else None,
            at=report_at,
        )
        return {
            "ok": True,
            "message": f"银行回执 {receipt_no} 已补报：{voucher_no} {report_amount:.0f}万到账；"
                       f"工程尚欠变为 {summary['工程尚欠金额']:.0f}万（回包前 {frozen_before['当时欠款']:.0f}万口径见凭单快照）",
            "receipt_no": receipt_no,
            "voucher": self._voucher_view(self.find_voucher(voucher_no)),
            "board": summary,
            "frozen_before": frozen_before,
            "frozen_after": frozen_after,
            "frozen_intact": intact,
        }

    # ── 供既有模块列表 enrichment 使用 ────────────────────────────────
    def _board_of(self, voucher: dict[str, Any]) -> dict[str, Any] | None:
        phase = self.find_phase(voucher.get("工程编号", ""), voucher.get("期次", ""))
        return self.summarize_phase(phase) if phase else None

    def phase_summaries_for_engineering_code(self, project_code: str) -> list[dict[str, Any]]:
        return [
            self.summarize_phase(p)
            for p in self.phases()
            if str(p.get("工程编号", "")) == str(project_code or "")
        ]

    def quota_brief_for_engineering(self, project_code: str) -> dict[str, Any] | None:
        summaries = self.phase_summaries_for_engineering_code(project_code)
        if not summaries:
            return None
        return {
            "工程编号": project_code,
            "期次": [s["期次"] for s in summaries],
            "核签额度合计": round(sum(s["核签额度"] for s in summaries), 2),
            "已到款合计": round(sum(s["已到款金额"] for s in summaries), 2),
            "已批准未到账合计": round(sum(s["已批准未到账金额"] for s in summaries), 2),
            "可再批准额度合计": round(sum(s["可再批准额度"] for s in summaries), 2),
            "工程尚欠合计": round(sum(s["工程尚欠金额"] for s in summaries), 2),
            "phases": [
                {
                    "期次": s["期次"],
                    "核签额度": s["核签额度"],
                    "已到款金额": s["已到款金额"],
                    "已批准未到账金额": s["已批准未到账金额"],
                    "可再批准额度": s["可再批准额度"],
                    "工程尚欠金额": s["工程尚欠金额"],
                }
                for s in summaries
            ],
        }


board = FundPhaseBoardService()


# ── 通用资源路由用的轻量模块服务（列表/详情/导出仍走 /api/{module}） ──
class EngineeringPhaseService(BaseModuleService):
    MODULE = "engineering_phase"
    ENTITY = "治理期次"
    LIST_FIELDS = ["工程编号", "工程名称", "期次", "期次编号", "核签额度", "金额单位",
                   "核签日期", "核签人", "关联工程", "备注说明"]
    REQUIRED_FIELDS = ["工程编号", "工程名称", "期次", "核签额度"]
    STATUS_ORDER = ["核签生效", "核签调整", "核签失效"]
    ACTION_RULES: dict[str, str] = {}


class FundVoucherModuleService(BaseModuleService):
    MODULE = "fund_voucher"
    ENTITY = "拨付凭单"
    LIST_FIELDS = ["凭单编号", "工程编号", "工程名称", "期次", "申请金额", "批准金额",
                   "到账金额", "经办人", "领出人", "审批人", "回执状态", "银行回执号",
                   "核签期次", "凭单金额", "当时欠款", "制单日期", "备注说明"]
    REQUIRED_FIELDS = ["凭单编号", "工程编号", "期次", "申请金额"]
    STATUS_ORDER = VOUCHER_STATUSES
    ACTION_RULES: dict[str, str] = {}


class BankReceiptService(BaseModuleService):
    MODULE = "bank_receipt"
    ENTITY = "银行回执"
    LIST_FIELDS = ["回执编号", "凭单编号", "工程编号", "工程名称", "期次", "金额",
                   "金额单位", "回执状态", "回包时间", "报送人", "备注说明"]
    REQUIRED_FIELDS = ["回执编号", "凭单编号", "金额"]
    STATUS_ORDER = ["待回包", "已回包", "退回"]
    ACTION_RULES: dict[str, str] = {}


class FundCheckService(BaseModuleService):
    MODULE = "fund_check"
    ENTITY = "额度核验单"
    LIST_FIELDS = ["核验编号", "核验类型", "工程编号", "期次", "凭单编号", "申请金额",
                  "核签额度", "已到款金额", "已批准未到账金额", "可再批准额度",
                  "实际可办额度", "本次申请可办", "结论", "核验人", "核验时间", "核验说明"]
    REQUIRED_FIELDS = ["核验编号", "工程编号", "期次"]
    STATUS_ORDER = ["核验通过", "核验未过"]
    ACTION_RULES: dict[str, str] = {}


class FundEventService(BaseModuleService):
    MODULE = "fund_event"
    ENTITY = "资金额度事件"
    LIST_FIELDS = ["事件序号", "时间", "动作", "操作人", "凭单编号", "工程编号", "期次",
                   "金额", "说明", "批准后占用合计", "可再批准额度", "工程尚欠"]
    REQUIRED_FIELDS = ["动作", "时间"]
    STATUS_ORDER: list[str] = []
    ACTION_RULES: dict[str, str] = {}
