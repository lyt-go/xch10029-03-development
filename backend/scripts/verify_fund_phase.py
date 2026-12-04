#!/usr/bin/env python3
"""EN-831 分期资金看板场景端到端核验脚本（仅用标准库）。

会在临时 SQLite 上启动一个 uvicorn 子进程，按任务书顺序重放：
  1. 初始看板：EN-831 一期核签80 / 实到30 / 在途20；CH-779 实际可办30
  2. 甲领出 FP-408（25万）但暂不送审 —— 领出不占额度；乙领不到/不能重复领
  3. 乙就同一期提交 FP-409（15万）并先获批 —— 乙占到15万额度
  4. 甲送审 FP-408（25万）并批准核验 —— 超额驳回，接口说明其他凭单占用+银行未回包
  5. 银行补报 FP-407 的20万回执 —— 尚欠 50→30；原凭单冻结值不变
  6. 甲按重核意见改报15万再送审获批 —— 本期有效拨付恰好80万封顶
  7. 再送1万应被拒（额度耗尽）；同名工程/其他期次到款始终隔离

用法：
    cd backend
    .venv/bin/python scripts/verify_fund_phase.py
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
BASE_URL = ""
FAILURES: list[str] = []
CHECKS = 0
TRACE: list[str] = []


def log(line: str = "") -> None:
    print(line)
    TRACE.append(line)


def check(name: str, condition: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    mark = "PASS" if condition else "FAIL"
    line = f"[{mark}] {name}" + (f" —— {detail}" if detail and not condition else f" ({detail})" if detail else "")
    log(line)
    if not condition:
        FAILURES.append(f"{name} :: {detail}")


def http(method: str, path: str, body: dict | None = None) -> dict:
    url = f"{BASE_URL}{path}"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            raise AssertionError(f"HTTP {exc.code} {path}: {raw[:500]}") from exc


def wait_health(port: int, proc: subprocess.Popen) -> None:
    global BASE_URL
    BASE_URL = f"http://127.0.0.1:{port}"
    deadline = time.time() + 40
    last_err = ""
    while time.time() < deadline:
        if proc.poll() is not None:
            out = proc.stdout.read().decode("utf-8", "replace") if proc.stdout else ""
            raise RuntimeError(f"uvicorn 提前退出:\n{out[-3000:]}")
        try:
            with urllib.request.urlopen(f"{BASE_URL}/api/health", timeout=3) as resp:
                if resp.status == 200:
                    return
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
            time.sleep(0.5)
    raise RuntimeError(f"后端 40s 内未就绪: {last_err}")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main() -> int:
    db_fd, db_path = tempfile.mkstemp(prefix="fp_scenario_", suffix=".sqlite3")
    os.close(db_fd)
    port = free_port()
    env = {**os.environ, "WORKBENCH_DB": db_path, "PYTHONPATH": str(BACKEND_DIR)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(BACKEND_DIR), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        wait_health(port, proc)
        run_scenario()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        Path(db_path).unlink(missing_ok=True)

    log("\n════════════════ 场景结论 ════════════════")
    log(f"断言 {CHECKS} 项，失败 {len(FAILURES)} 项")
    if FAILURES:
        log("失败项：")
        for item in FAILURES:
            log(f"  - {item}")
        report = Path("/tmp/fund_phase_scenario_trace.txt")
        report.write_text("\n".join(TRACE), encoding="utf-8")
        log(f"完整轨迹已写入 {report}")
        return 1
    log("全部断言通过：CH-779 初始可办30万；乙 FP-409 先占15万；甲 FP-408(25万) 超额被驳；"
        "银行回包后尚欠 50→30 且凭单冻结值不变；甲改报15万后恰好封顶80万。")
    Path("/tmp/fund_phase_scenario_trace.txt").write_text("\n".join(TRACE), encoding="utf-8")
    return 0


def run_scenario() -> None:
    log("──────── 步骤0：初始分期资金看板 ────────")
    board = http("GET", "/api/fund-phase/dashboard")
    t = board["target"]
    check("目标期次为 EN-831/一期", t["工程编号"] == "EN-831" and t["期次"] == "一期",
          f"实际 {t['工程编号']}/{t['期次']}")
    check("一期核签额度=80万", t["核签额度"] == 80.0, str(t["核签额度"]))
    check("一期已到款=30万（不含同名/二期）", t["已到款金额"] == 30.0, str(t["已到款金额"]))
    check("一期已批准未到账(在途)=20万", t["已批准未到账金额"] == 20.0, str(t["已批准未到账金额"]))
    check("已批准占用=50万(30到账+20在途)", t["已批准占用金额"] == 50.0, str(t["已批准占用金额"]))
    check("初始可再批准额度=30万", t["可再批准额度"] == 30.0, str(t["可再批准额度"]))
    arrears_before = t["工程尚欠金额"]
    check("银行回包前工程尚欠=50万(80-30)", arrears_before == 50.0, str(arrears_before))

    traps = {(x["工程编号"], x["期次"]): x for x in board["isolation_traps"]}
    check("隔离陷阱含 EN-831 二期(被排除到款40)",
          ("EN-831", "二期") in traps and traps[("EN-831", "二期")]["被排除到款金额"] == 40.0,
          str(traps.get(("EN-831", "二期"))))
    check("隔离陷阱含同名 EN-902 一期(被排除到款60)",
          ("EN-902", "一期") in traps and traps[("EN-902", "一期")]["被排除到款金额"] == 60.0,
          str(traps.get(("EN-902", "一期"))))
    p2 = next(p for p in board["phases"] if p["工程编号"] == "EN-831" and p["期次"] == "二期")
    p902 = next(p for p in board["phases"] if p["工程编号"] == "EN-902")
    check("二期在途30万独立列示", p2["已批准未到账金额"] == 30.0, str(p2["已批准未到账金额"]))
    check("同名工程60万到账独立列示", p902["已到款金额"] == 60.0, str(p902["已到款金额"]))

    ch779 = http("GET", "/api/fund-phase/checks/CH-779")["check"]
    check("CH-779 存在且实际可办=30万", ch779["实际可办额度"] == 30.0 and ch779["结论"] == "可办理",
          f"{ch779.get('实际可办额度')}/{ch779.get('结论')}")
    check("CH-779 说明含 FP-407 在途20万占用",
          "FP-407" in ch779["核验说明"] and "20" in ch779["核验说明"], ch779["核验说明"])

    # 工程列表欠款 / 资金工作台额度来自关联期次
    eng = http("GET", "/api/engineering_treat?size=200")
    en831 = next(r for r in eng["items"] if r.get("工程编号") == "EN-831")
    check("工程列表 EN-831 带期次派生欠款(两期合计130)", en831.get("工程尚欠(万元)") == 130.0,
          str(en831.get("工程尚欠(万元)")))
    check("工程列表 EN-831 期次核签额度合计=200", en831.get("期次核签额度(万元)") == 200.0,
          str(en831.get("期次核签额度(万元)")))
    fund = http("GET", "/api/fund_allocate?size=200")
    fund831 = next(r for r in fund["items"] if r.get("关联工程") == "engineering_treat-4")
    check("资金工作台台账行审批额度来自关联期次",
          fund831.get("期次核签额度(万元)") == 200.0 and "EN-831" in str(fund831.get("关联治理期次")),
          str({k: fund831.get(k) for k in ("期次核签额度(万元)", "关联治理期次")}))

    log("\n──────── 步骤1：甲从看板领出 FP-408（25万），暂不送审 ────────")
    claim = http("POST", "/api/fund-phase/vouchers/FP-408/claim", {"actor": "甲"})
    check("甲领出 FP-408 成功", claim["ok"] and claim["voucher"]["status"] == "已领出"
          and claim["voucher"]["领出人"] == "甲", claim.get("message", ""))
    board2 = http("GET", "/api/fund-phase/dashboard")["target"]
    check("领出不占用额度：可再批准仍=30", board2["可再批准额度"] == 30.0
          and board2["已批准占用金额"] == 50.0,
          f"available={board2['可再批准额度']} occupied={board2['已批准占用金额']}")
    steal = http("POST", "/api/fund-phase/vouchers/FP-408/claim", {"actor": "乙"})
    check("FP-408 已被甲领出，乙不能重复领", steal["ok"] is False and "甲" in steal["message"],
          steal.get("message", ""))

    log("\n──────── 步骤2：乙就同一期提交 15万 并先进入审批/获批 ────────")
    y = http("POST", "/api/fund-phase/vouchers", {
        "project_code": "EN-831", "phase_name": "一期", "amount": 15,
        "actor": "乙", "remark": "乙经办人同一期提交的15万"})
    check("乙的15万凭单创建并送审成功", y["ok"] and y["voucher"]["status"] == "已送审", y.get("message", ""))
    y_no = y["voucher"]["凭单编号"]
    check("乙凭单编号为 FP-409（FP-408 之后的下一张）", y_no == "FP-409", y_no)
    board3 = http("GET", "/api/fund-phase/dashboard")["target"]
    check("乙送审未批准前不占额度：占用仍=50、可再批准=30",
          board3["已批准占用金额"] == 50.0 and board3["可再批准额度"] == 30.0
          and board3["已送审未批准金额"] == 15.0,
          f"occupied={board3['已批准占用金额']} available={board3['可再批准额度']} submitted={board3['已送审未批准金额']}")

    yappr = http("POST", f"/api/fund-phase/vouchers/{y_no}/approve", {"actor": "资金审批岗"})
    check("乙 FP-409(15万) 批准成功", yappr["ok"] and yappr["voucher"]["status"] == "已批准",
          yappr.get("message", ""))
    check("乙批准生成核验单 CH-780", yappr["check"]["核验编号"] == "CH-780", yappr["check"]["核验编号"])
    board4 = http("GET", "/api/fund-phase/dashboard")["target"]
    check("乙获批后占到15万：占用=65、可再批准=15",
          board4["已批准占用金额"] == 65.0 and board4["可再批准额度"] == 15.0,
          f"occupied={board4['已批准占用金额']} available={board4['可再批准额度']}")
    check("乙获批后现金尚欠仍=50（无回执）", board4["工程尚欠金额"] == 50.0, str(board4["工程尚欠金额"]))

    log("\n──────── 步骤3：甲才送审 FP-408（25万）并请求批准 ────────")
    sub = http("POST", "/api/fund-phase/vouchers/FP-408/submit", {"actor": "甲", "amount": 25})
    check("甲 FP-408 送审成功", sub["ok"] and sub["voucher"]["status"] == "已送审", sub.get("message", ""))
    check("送审预检已提示25>当前可办15", sub["precheck"]["passed"] is False
          and sub["precheck"]["available_amount"] == 15.0,
          json.dumps(sub.get("precheck", {}), ensure_ascii=False)[:300])

    appr = http("POST", "/api/fund-phase/vouchers/FP-408/approve", {"actor": "资金审批岗"})
    check("甲 FP-408(25万) 超额批准被驳回（ok=false）", appr["ok"] is False, appr.get("message", ""))
    fail = appr.get("failure", {})
    check("失败码 QUOTA_EXCEEDED 且缺口=10万",
          fail.get("code") == "QUOTA_EXCEEDED" and fail.get("shortfall_amount") == 10.0
          and fail.get("available_amount") == 15.0,
          json.dumps({k: fail.get(k) for k in ("code", "shortfall_amount", "available_amount")}, ensure_ascii=False))
    check("主因判定为其他凭单占用(FP-409/乙)",
          fail.get("primary_cause") == "OTHER_VOUCHER_OCCUPATION"
          and any(b.get("凭单编号") == "FP-409" and b.get("经办人") == "乙" for b in fail.get("blockers", [])),
          fail.get("primary_cause", ""))
    check("原因同时说明银行尚未回包(FP-407 在途20)",
          "BANK_RECEIPT_PENDING" in fail.get("cause_codes", [])
          and any(b.get("凭单编号") == "FP-407" for b in fail.get("blockers", [])),
          str(fail.get("cause_codes")))
    check("审批接口人话信息同时点名 FP-409/乙/15 与 FP-407/银行回包",
          all(token in appr["message"] for token in ("FP-409", "乙", "15", "FP-407", "回包")),
          appr.get("message", ""))
    fp408 = http("GET", "/api/fund-phase/vouchers/FP-408")["voucher"]
    check("FP-408 状态=审批驳回且未占用额度", fp408["status"] == "审批驳回", fp408["status"])
    board5 = http("GET", "/api/fund-phase/dashboard")["target"]
    check("驳回后额度不变：占用=65、可再批准=15",
          board5["已批准占用金额"] == 65.0 and board5["可再批准额度"] == 15.0,
          f"occupied={board5['已批准占用金额']} available={board5['可再批准额度']}")

    log("\n──────── 步骤4：银行补报 FP-407 的20万回执 ────────")
    before407 = http("GET", "/api/fund-phase/vouchers/FP-407")["voucher"]
    frozen_before = (before407["核签期次"], before407["凭单金额"], before407["当时欠款"])
    check("补报前 FP-407 冻结值=(EN-831/一期, 20, 当时欠款50)",
          frozen_before == ("EN-831 / 一期", 20.0, 50.0), str(frozen_before))

    rec = http("POST", "/api/fund-phase/vouchers/FP-407/receipt", {
        "amount": 20, "receipt_no": "BK-20261204-407",
        "actor": "银行回执补报", "at": "2026-12-04 18:00"})
    check("FP-407 回执补报成功", rec["ok"] and rec.get("frozen_intact") is True, rec.get("message", ""))
    after407 = http("GET", "/api/fund-phase/vouchers/FP-407")["voucher"]
    frozen_after = (after407["核签期次"], after407["凭单金额"], after407["当时欠款"])
    check("补报后 FP-407 冻结的期次/金额/当时欠款仍为(EN-831/一期,20,50)",
          frozen_after == frozen_before == ("EN-831 / 一期", 20.0, 50.0), str(frozen_after))
    check("FP-407 状态变已到账、到账金额=20",
          after407["status"] == "已到账" and after407["到账金额"] == 20.0
          and after407["银行回执号"] == "BK-20261204-407", after407["status"])
    board6 = http("GET", "/api/fund-phase/dashboard")["target"]
    arrears_after = board6["工程尚欠金额"]
    check("银行回包后工程尚欠=30万(80-50)", arrears_after == 30.0, str(arrears_after))
    # FP-407 的20已转入已到款；乙的 FP-409(15) 已批准但银行未回包，仍留在在途桶
    in_transit_codes = [o["凭单编号"] for o in board6["在途凭单"]]
    check("已到款分列更新为50万；在途桶仅剩乙 FP-409 的15万",
          board6["已到款金额"] == 50.0 and board6["已批准未到账金额"] == 15.0
          and in_transit_codes == ["FP-409"],
          f"received={board6['已到款金额']} pending={board6['已批准未到账金额']} in_transit={in_transit_codes}")
    check("回执回包不释放批准额度：占用仍=65、可再批准仍=15",
          board6["已批准占用金额"] == 65.0 and board6["可再批准额度"] == 15.0,
          f"occupied={board6['已批准占用金额']} available={board6['可再批准额度']}")
    # FP-408 自己的冻结当时欠款也不得被全局回包改写
    fp408b = http("GET", "/api/fund-phase/vouchers/FP-408")["voucher"]
    check("FP-408 冻结当时欠款仍=50（不被新值30覆盖）", fp408b["当时欠款"] == 50.0,
          str(fp408b["当时欠款"]))
    # 隔离仍然成立
    board7 = http("GET", "/api/fund-phase/dashboard")
    t7 = board7["target"]
    check("回包后目标期次已到款恰为50（30+20），未混入二期40/同名60",
          t7["已到款金额"] == 50.0, str(t7["已到款金额"]))

    log("\n──────── 步骤5：甲需重核，改报15万后重新送审获批（封顶80） ────────")
    resub = http("POST", "/api/fund-phase/vouchers/FP-408/submit", {"actor": "甲", "amount": 15})
    check("甲按重核意见改报15万重新送审", resub["ok"] and resub["precheck"]["passed"] is True,
          resub.get("message", ""))
    appr2 = http("POST", "/api/fund-phase/vouchers/FP-408/approve", {"actor": "资金审批岗"})
    check("改报15万后 FP-408 批准成功", appr2["ok"] and appr2["voucher"]["status"] == "已批准",
          appr2.get("message", ""))
    board8 = http("GET", "/api/fund-phase/dashboard")["target"]
    check("新批准后本期有效拨付总额=80万，恰好不越界",
          board8["本期有效拨付总额"] == 80.0 and board8["可再批准额度"] == 0.0
          and board8["额度是否越界"] is False,
          f"effective={board8['本期有效拨付总额']} available={board8['可再批准额度']}")

    log("\n──────── 步骤6：额度耗尽后再送1万必须失败并说明占用 ────────")
    d = http("POST", "/api/fund-phase/vouchers", {
        "project_code": "EN-831", "phase_name": "一期", "amount": 1, "actor": "丁"})
    d_no = d["voucher"]["凭单编号"]
    dappr = http("POST", f"/api/fund-phase/vouchers/{d_no}/approve", {"actor": "资金审批岗"})
    check("80万封顶后1万送审被拒", dappr["ok"] is False
          and dappr["failure"]["available_amount"] == 0.0
          and dappr["failure"]["shortfall_amount"] == 1.0,
          dappr.get("message", ""))

    log("\n──────── 步骤7：通用资源接口/动作别名与事件台账 ────────")
    generic = http("GET", "/api/fund_voucher?size=200")
    nos = {v["凭单编号"] for v in generic["items"]}
    check("通用 /api/fund_voucher 列表含全部凭单编号",
          {"FP-406", "FP-407", "FP-408", "FP-409"} <= nos, str(sorted(nos)))
    gen = http("POST", "/api/fund-phase/generate-next",
               {"project_code": "EN-831", "phase_name": "一期", "actor": "核验脚本"})
    alias_id = gen["voucher"]["id"]
    alias_no = gen["voucher"]["凭单编号"]
    alias = http("POST", f"/api/fund_voucher/{alias_id}/actions",
                {"action": "领出凭单", "actor": "丙"})
    check(f"通用动作别名 /api/fund_voucher/{alias_id}/actions 可驱动 {alias_no} 领出",
          alias.get("ok") is True and alias["voucher"]["领出人"] == "丙", alias.get("message", ""))
    events = http("GET", "/api/fund-phase/events?project_code=EN-831")["items"]
    actions = [(e["动作"], e.get("凭单编号"), e.get("操作人")) for e in events]
    check("事件台账记录乙批准 FP-409、甲驳回 FP-408、回执 FP-407",
          ("批准凭单", "FP-409", "资金审批岗") in actions
          and ("审批驳回", "FP-408", "资金审批岗") in actions
          and ("银行回执回包", "FP-407", "银行回执补报") in actions,
          str(actions))
    eng2 = http("GET", "/api/engineering_treat?size=200")
    en831b = next(r for r in eng2["items"] if r.get("工程编号") == "EN-831")
    check("银行回包后工程列表 EN-831 两期欠款合计=110(一期30+二期80)",
          en831b.get("工程尚欠(万元)") == 110.0, str(en831b.get("工程尚欠(万元)")))

    log("\n──────── 时序答案汇总 ────────")
    log("• CH-779（初始，FP-407 20万在途占用）：实际可再批准 30万；FP-408 申请25万本可办理。")
    log("• 额度占用时序：FP-406 30万(种子已到账) → FP-407 20万(种子已批准在途) "
        "→ 乙 FP-409 15万(场景中先获批，占用累计65，余15) → 甲 FP-408 25万首次批准被驳(不占额度) "
        "→ 回执回包不释放额度 → 甲改报15万获批(累计80，封顶)。")
    log("• 谁可继续：乙 FP-409 已批准可继续拨付/到账；甲 FP-408 首次需重核(改报≤15万)，重核后可继续。")
    log(f"• 工程尚欠：银行回包前 {arrears_before:.0f}万（80-实到30）；"
        f"FP-407 20万回执回包后 {arrears_after:.0f}万（80-实到50）。")


if __name__ == "__main__":
    raise SystemExit(main())
