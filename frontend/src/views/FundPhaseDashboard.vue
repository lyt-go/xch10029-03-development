<template>
  <section class="page fund-board" data-testid="fund-phase-board">
    <header class="page-head">
      <div>
        <h2>分期资金看板</h2>
        <p class="page-desc">
          按治理期次（工程编号 + 期次）核对到款：<strong>已到款</strong>与<strong>已批准未到账（在途）</strong>分列；
          批准前核验凭单对应期次与可再批准额度，新批准后本期有效拨付总额不得越过核签额度。
        </p>
      </div>
      <div class="page-actions">
        <label class="actor-pick">
          <span>当前操作人</span>
          <select v-model="actor" data-testid="actor-select">
            <option value="甲">甲（财务）</option>
            <option value="乙">乙（经办人）</option>
            <option value="资金审批岗">资金审批岗</option>
            <option value="银行回执补报">银行回执补报</option>
          </select>
        </label>
        <button class="btn" data-testid="refresh-board" type="button" :disabled="loading" @click="reload">
          {{ loading ? '刷新中…' : '刷新看板' }}
        </button>
        <button class="btn" data-testid="generate-next" type="button" :disabled="busy !== ''" @click="generateNext">
          生成下一笔凭单
        </button>
        <button class="btn primary" data-testid="replay-scenario" type="button" :disabled="busy !== ''" @click="replayScenario">
          一键重演 EN-831 场景
        </button>
      </div>
    </header>

    <p v-if="loadError" role="alert" class="error-text">看板读取失败：{{ loadError }}
      <button class="link" type="button" @click="reload">重试</button>
    </p>
    <p v-else-if="loading && !board" role="status">正在加载分期资金看板…</p>

    <template v-if="board && target">
      <!-- 目标期次 KPI -->
      <div class="stat-row kpi-row" data-testid="target-kpis" data-phase="EN-831/一期">
        <article class="stat-card kpi" data-testid="stat-cap">
          <span class="stat-label">EN-831 一期 · 核签额度</span>
          <strong class="stat-value">{{ fmt(target.核签额度) }}<small>万</small></strong>
          <span class="kpi-sub">{{ target.核签日期 }} 核签 · {{ target.核签人 }}</span>
        </article>
        <article class="stat-card kpi kpi-received" data-testid="stat-received">
          <span class="stat-label">已到款（银行已回包）</span>
          <strong class="stat-value">{{ fmt(target.已到款金额) }}<small>万</small></strong>
          <span class="kpi-sub">仅含 EN-831/一期 回执</span>
        </article>
        <article class="stat-card kpi kpi-pending" data-testid="stat-pending">
          <span class="stat-label">已批准未到账（在途）</span>
          <strong class="stat-value">{{ fmt(target.已批准未到账金额) }}<small>万</small></strong>
          <span class="kpi-sub">批准即占额度，回执未回包</span>
        </article>
        <article class="stat-card kpi" data-testid="stat-occupied">
          <span class="stat-label">已批准有效拨付占用</span>
          <strong class="stat-value">{{ fmt(target.已批准占用金额) }}<small>万</small></strong>
          <span class="kpi-sub">核签上限 {{ fmt(target.核签额度) }} 万</span>
        </article>
        <article class="stat-card kpi kpi-available" :class="{ 'kpi-zero': target.可再批准额度 <= 0 }" data-testid="stat-available">
          <span class="stat-label">可再批准额度</span>
          <strong class="stat-value">{{ fmt(target.可再批准额度) }}<small>万</small></strong>
          <span class="kpi-sub">批准前核验口径</span>
        </article>
        <article class="stat-card kpi kpi-arrears" data-testid="stat-arrears">
          <span class="stat-label">工程尚欠（现金口径）</span>
          <strong class="stat-value">{{ fmt(target.工程尚欠金额) }}<small>万</small></strong>
          <span class="kpi-sub">核签 {{ fmt(target.核签额度) }} − 已到款 {{ fmt(target.已到款金额) }}</span>
        </article>
      </div>

      <!-- CH-779 核验单 -->
      <section class="check-banner" data-testid="check-CH-779" :class="seedCheck?.本次申请可办 ? 'ok' : 'bad'">
        <div class="check-head">
          <h3>额度核验单 {{ seedCheck?.核验编号 ?? 'CH-779' }}
            <span class="badge" :class="seedCheck?.本次申请可办 ? 'badge-ok' : 'badge-bad'">{{ seedCheck?.核验结论 }}</span>
          </h3>
          <span class="check-meta">{{ seedCheck?.核验时间 }} · {{ seedCheck?.核验人 }} · 对应凭单 {{ seedCheck?.凭单编号 }}</span>
        </div>
        <p class="check-msg">{{ seedCheck?.核验说明 }}</p>
        <div class="check-numbers">
          <span>核签 <b>{{ fmt(seedCheck?.核签额度) }}</b> 万</span>
          <span>已到款 <b>{{ fmt(seedCheck?.已到款金额) }}</b> 万</span>
          <span>在途占用 <b>{{ fmt(seedCheck?.已批准未到账金额) }}</b> 万</span>
          <span>已批准占用 <b>{{ fmt(seedCheck?.已批准占用金额) }}</b> 万</span>
          <span class="hl">CH-779 实际可办 <b data-testid="ch779-affordable">{{ fmt(seedCheck?.实际可办额度) }}</b> 万</span>
        </div>
      </section>

      <!-- 最新动作结果 -->
      <section v-if="latest" class="result-panel" :class="latest.ok ? 'result-ok' : 'result-bad'" data-testid="action-result">
        <div class="result-head">
          <strong>{{ latest.ok ? '操作成功' : '操作被拦截' }}</strong>
          <span v-if="latest.voucher" class="result-voucher">{{ latest.voucher.凭单编号 }} · {{ latest.voucher.status }}</span>
        </div>
        <p class="result-msg" data-testid="action-message">{{ latest.message }}</p>
        <p v-if="latest.advice" class="result-advice">处置建议：{{ latest.advice }}</p>
        <div v-if="gate" class="gate-detail" data-testid="gate-detail">
          <div class="gate-codes">
            <span v-for="code in gate.cause_codes || []" :key="code" class="cause-tag" :data-testid="`cause-${code}`">{{ causeLabel(code) }}</span>
            <span v-if="gate.code && gate.code !== 'OK'" class="cause-tag cause-code">{{ gate.code }}</span>
          </div>
          <ul v-if="gate.blockers && gate.blockers.length" class="blocker-list">
            <li v-for="(b, i) in gate.blockers" :key="`${b.凭单编号}-${i}`" :data-testid="`blocker-${b.凭单编号}`">
              <b>{{ b.凭单编号 }}</b>（{{ b.经办人 || '经办人' }}，{{ fmt(b.金额) }}万）：{{ b.message || b.占用类型 }}
            </li>
          </ul>
        </div>
      </section>

      <!-- 场景操作台 -->
      <section class="console card" data-testid="scenario-console">
        <h3>场景操作台（甲领出 FP-408 暂不送审 → 乙 15 万先批 → 甲送审 → 银行回包）</h3>
        <div class="console-grid">
          <div class="console-col">
            <h4>甲 · FP-408（申请 25 万）</h4>
            <div class="console-row">
              <button class="btn" data-testid="claim-FP-408" type="button" :disabled="busy !== ''" @click="actClaim408">
                ① 甲领出 FP-408
              </button>
              <label class="amount-input">金额(万)
                <input v-model.number="fp408Amount" type="number" min="0" step="1" data-testid="fp408-amount" />
              </label>
              <button class="btn" data-testid="submit-FP-408" type="button" :disabled="busy !== ''" @click="actSubmit408">
                ④ 甲送审
              </button>
              <button class="btn primary" data-testid="approve-FP-408" type="button" :disabled="busy !== ''" @click="actApprove408">
                ⑤ 批准核验
              </button>
              <button class="btn ghost" data-testid="precheck-FP-408" type="button" :disabled="busy !== ''" @click="actPrecheck408">
                批准前预检
              </button>
            </div>
          </div>
          <div class="console-col">
            <h4>乙 · 同一期新提交 15 万（先进入审批）</h4>
            <div class="console-row">
              <label class="amount-input">金额(万)
                <input v-model.number="yAmount" type="number" min="0" step="1" data-testid="y-amount" />
              </label>
              <button class="btn" data-testid="create-y-voucher" type="button" :disabled="busy !== ''" @click="actCreateY">
                ② 乙提交申请
              </button>
              <button class="btn primary" data-testid="approve-y" type="button" :disabled="busy !== ''" @click="actApproveY">
                ③ 乙的凭单先批准
              </button>
            </div>
          </div>
          <div class="console-col">
            <h4>银行回执随后补报（FP-407 在途 20 万）</h4>
            <div class="console-row">
              <label class="amount-input">金额(万)
                <input v-model.number="receiptAmount" type="number" min="0" step="1" data-testid="receipt-amount" />
              </label>
              <label class="amount-input receipt-no">回执号
                <input v-model="receiptNo" type="text" data-testid="receipt-no" />
              </label>
              <button class="btn" data-testid="receipt-FP-407" type="button" :disabled="busy !== ''" @click="actReceipt407">
                ⑥ 补报银行回执
              </button>
            </div>
          </div>
        </div>
        <div v-if="replayLog.length" class="replay-log" data-testid="replay-log">
          <p v-for="(line, i) in replayLog" :key="i" :class="line.startsWith('✗') ? 'log-bad' : line.startsWith('==') ? 'log-title' : 'log-ok'">{{ line }}</p>
        </div>
      </section>

      <!-- 各治理期次核对总表 -->
      <h3>按治理期次核对（严格键：工程编号 + 期次）</h3>
      <div class="table-scroll">
        <table class="data-table" data-testid="phase-table">
          <thead>
            <tr>
              <th>工程编号</th><th>工程名称</th><th>期次</th><th>核签额度</th>
              <th>已到款</th><th>已批准未到账</th><th>已批准占用</th>
              <th>可再批准额度</th><th>工程尚欠</th><th>状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="p in board.phases" :key="String(p.phase_id)" :data-testid="`phase-row-${p.phase_id}`"
                :class="{ 'target-row': p.工程编号 === 'EN-831' && p.期次 === '一期' }">
              <td><b>{{ p.工程编号 }}</b></td>
              <td>{{ p.工程名称 }}</td>
              <td>{{ p.期次 }}<span v-if="p.工程编号 === 'EN-831' && p.期次 === '一期'" class="badge badge-ok target-badge">目标</span></td>
              <td>{{ fmt(p.核签额度) }}</td>
              <td class="num received">{{ fmt(p.已到款金额) }}</td>
              <td class="num pending">{{ fmt(p.已批准未到账金额) }}</td>
              <td class="num">{{ fmt(p.已批准占用金额) }}</td>
              <td class="num available">{{ fmt(p.可再批准额度) }}</td>
              <td class="num arrears">{{ fmt(p.工程尚欠金额) }}</td>
              <td>{{ p.额度是否越界 ? '越界' : '正常' }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- 隔离核对 -->
      <section class="isolation card" data-testid="isolation-panel">
        <h3>同名工程 / 其他期次隔离核对</h3>
        <p class="page-desc">以下到款与 EN-831 一期键不匹配，看板核对 EN-831 一期 30 万（回包后 50 万）时一律排除：</p>
        <div class="table-scroll">
          <table class="data-table">
            <thead><tr><th>工程编号</th><th>工程名称</th><th>期次</th><th>被排除到款</th><th>被排除在途</th><th>排除原因</th></tr></thead>
            <tbody>
              <tr v-for="trap in board.isolation_traps" :key="`${trap.工程编号}-${trap.期次}`" data-testid="isolation-trap">
                <td>{{ trap.工程编号 }}</td><td>{{ trap.工程名称 }}</td><td>{{ trap.期次 }}</td>
                <td class="num">{{ fmt(trap.被排除到款金额) }}</td>
                <td class="num">{{ fmt(trap.被排除在途金额) }}</td>
                <td>{{ trap.排除原因 }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <!-- 两个资金桶 -->
      <div class="bucket-grid">
        <section class="card bucket bucket-received" data-testid="bucket-received">
          <h3>已到款（银行回执已回包） · EN-831 一期</h3>
          <div class="table-scroll">
            <table class="data-table">
              <thead><tr><th>回执编号</th><th>凭单</th><th>金额(万)</th><th>回包时间</th><th>报送人</th></tr></thead>
              <tbody>
                <tr v-for="r in target.回执" :key="r.id" data-testid="received-row">
                  <td>{{ r.回执编号 }}</td><td>{{ r.凭单编号 }}</td><td class="num">{{ fmt(r.金额) }}</td>
                  <td>{{ r.回包时间 || '—' }}</td><td>{{ r.报送人 || '—' }}</td>
                </tr>
                <tr v-if="!target.回执.length"><td colspan="5" class="empty-state">暂无已回包回执</td></tr>
              </tbody>
            </table>
          </div>
        </section>

        <section class="card bucket bucket-pending" data-testid="bucket-pending">
          <h3>已批准未到账（在途） · EN-831 一期</h3>
          <div class="table-scroll">
            <table class="data-table">
              <thead><tr><th>凭单</th><th>经办人</th><th>金额(万)</th><th>批准时间</th><th>回执状态</th><th>操作</th></tr></thead>
              <tbody>
                <tr v-for="o in target.在途凭单" :key="o.凭单编号" data-testid="pending-row">
                  <td><b>{{ o.凭单编号 }}</b></td><td>{{ o.经办人 || '—' }}</td><td class="num">{{ fmt(o.金额) }}</td>
                  <td>{{ o.批准时间 || '—' }}</td><td>{{ o.回执状态 }}</td>
                  <td>
                    <button class="link" type="button" :data-testid="`row-receipt-${o.凭单编号}`"
                            :disabled="busy !== ''" @click="actRowReceipt(o.凭单编号)">补报回执</button>
                  </td>
                </tr>
                <tr v-if="!target.在途凭单.length"><td colspan="6" class="empty-state">无在途款（全部已回包）</td></tr>
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <!-- 目标期次凭单台账 -->
      <h3>EN-831 一期拨付凭单台账（冻结核签期次 / 金额 / 当时欠款）</h3>
      <div class="table-scroll">
        <table class="data-table voucher-table" data-testid="voucher-table">
          <thead>
            <tr>
              <th>凭单编号</th><th>状态</th><th>申请</th><th>批准</th><th>到账</th>
              <th>经办人/领出人</th><th>核签期次(冻结)</th><th>金额(冻结)</th><th>当时欠款(冻结)</th>
              <th>最近核验</th><th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="v in target.凭证" :key="String(v.id)" :data-testid="`voucher-row-${v.id}`" :data-voucher-no="v.凭单编号">
              <td><b>{{ v.凭单编号 }}</b></td>
              <td><span class="status-pill" :class="`st-${v.status}`">{{ v.status }}</span></td>
              <td class="num">{{ fmt(v.申请金额) }}</td>
              <td class="num">{{ fmt(v.批准金额) }}</td>
              <td class="num">{{ fmt(v.到账金额) }}</td>
              <td>{{ v.经办人 || '—' }}<span v-if="v.领出人 && v.领出人 !== v.经办人"> / 领出 {{ v.领出人 }}</span></td>
              <td class="frozen">{{ v.核签期次 || '—' }}</td>
              <td class="num frozen">{{ fmt(v.凭单金额) }}</td>
              <td class="num frozen" data-testid="frozen-arrears">{{ fmt(v.当时欠款) }}</td>
              <td>
                <span v-if="v.最近核验编号">{{ v.最近核验编号 }}<br /><small :class="v.最近核验结果 === '通过' ? 'ok-text' : 'bad-text'">{{ v.最近核验结果 }}</small></span>
                <span v-else>—</span>
              </td>
              <td class="row-actions">
                <button v-if="v.status === '待领出'" class="link" type="button"
                        :data-testid="`row-claim-${v.凭单编号}`" :disabled="busy !== ''"
                        @click="actRowClaim(v.凭单编号)">领出</button>
                <button v-if="v.status === '已领出' || v.status === '审批驳回'" class="link" type="button"
                        :data-testid="`row-submit-${v.凭单编号}`" :disabled="busy !== ''"
                        @click="actRowSubmit(v.凭单编号, v.申请金额)">送审/重核</button>
                <button v-if="v.status === '已送审'" class="link" type="button"
                        :data-testid="`row-approve-${v.凭单编号}`" :disabled="busy !== ''"
                        @click="actRowApprove(v.凭单编号)">批准核验</button>
                <button v-if="v.status === '已批准'" class="link" type="button"
                        :data-testid="`row-receipt-${v.凭单编号}`" :disabled="busy !== ''"
                        @click="actRowReceipt(v.凭单编号)">补报回执</button>
                <button class="link" type="button" :data-testid="`row-precheck-${v.凭单编号}`"
                        :disabled="busy !== ''" @click="actPrecheck(v.凭单编号)">预检</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- 核验单历史 -->
      <h3>额度核验单记录（CH 序列）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>核验编号</th><th>凭单</th><th>结论</th><th>申请</th><th>可再批准/实际可办</th><th>主因</th><th>时间</th></tr></thead>
          <tbody>
            <tr v-for="c in board.checks" :key="String(c.id ?? c.核验编号)" data-testid="check-row">
              <td><b>{{ c.核验编号 }}</b></td><td>{{ c.凭单编号 }}</td>
              <td><span class="badge" :class="c.本次申请可办 ? 'badge-ok' : 'badge-bad'">{{ c.核验结论 }}</span></td>
              <td class="num">{{ fmt(c.本次申请金额) }}</td>
              <td class="num">{{ fmt(c.可再批准额度) }} / {{ fmt(c.实际可办额度) }}</td>
              <td>{{ c.超额原因 ? causeLabel(checkPrimaryCause(c)) : '—' }}</td>
              <td>{{ c.核验时间 }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- 事件台账 -->
      <h3>额度占用事件台账（谁在何时占到额度）</h3>
      <div class="table-scroll event-scroll">
        <table class="data-table">
          <thead><tr><th>序号</th><th>时间</th><th>动作</th><th>操作人</th><th>凭单</th><th>金额</th><th>占用后</th><th>可再批准</th><th>尚欠</th><th>说明</th></tr></thead>
          <tbody>
            <tr v-for="e in board.events" :key="e.id" :data-testid="`event-${e.事件序号}`">
              <td>{{ e.事件序号 }}</td><td class="nowrap">{{ e.时间 }}</td><td>{{ e.动作 }}</td><td>{{ e.操作人 }}</td>
              <td>{{ e.凭单编号 || '—' }}</td><td class="num">{{ fmt(e.金额) }}</td>
              <td class="num">{{ fmt(e.批准后占用合计) }}</td><td class="num">{{ fmt(e.可再批准额度) }}</td>
              <td class="num">{{ fmt(e.工程尚欠) }}</td><td class="event-detail">{{ e.说明 }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <footer class="page-foot">
      <span>金额单位：万元（后端同时保留元口径） · 数据来自后端分期资金看板服务</span>
      <span v-if="busy" class="error-text">正在处理：{{ busy }}…</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  api,
  fetchBoard,
  type ActionOutcome,
  type BoardResponse,
  type CheckRecord,
  type QuotaFailure,
} from '@/api/fund-phase'

const board = ref<BoardResponse | null>(null)
const loading = ref(false)
const loadError = ref('')
const busy = ref('')
const actor = ref('甲')
const fp408Amount = ref(25)
const yAmount = ref(15)
const receiptAmount = ref(20)
const receiptNo = ref('BK-20261204-407')
const latest = ref<ActionOutcome | null>(null)
const replayLog = ref<string[]>([])

const target = computed(() => board.value?.target ?? null)
const seedCheck = computed(() => board.value?.seed_check ?? null)
const gate = computed<QuotaFailure | null>(() => {
  const r = latest.value
  return r?.failure ?? r?.precheck ?? r?.gate ?? null
})

function fmt(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  const n = Number(value)
  return Number.isInteger(n) ? String(n) : n.toFixed(2)
}

function causeLabel(code: string): string {
  const map: Record<string, string> = {
    QUOTA_EXCEEDED: '超额越限',
    OTHER_VOUCHER_OCCUPATION: '其他凭单占用',
    BANK_RECEIPT_PENDING: '银行尚未回包',
    SETTLED_OCCUPATION: '已到账占用',
    QUOTA_CAP: '核签额度占满',
    AMOUNT_MISSING: '金额缺失',
  }
  return map[code] ?? code
}

function checkPrimaryCause(c: CheckRecord): string {
  const reason = c.超额原因 as { primary_cause?: string } | null | undefined
  return reason?.primary_cause ?? ''
}

async function reload(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    board.value = await fetchBoard()
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : '看板读取失败'
  } finally {
    loading.value = false
  }
}

async function runStep(label: string, task: () => Promise<ActionOutcome>): Promise<ActionOutcome | null> {
  busy.value = label
  try {
    const result = await task()
    latest.value = result
    await reload()
    return result
  } catch (error) {
    const message = error instanceof Error ? error.message : '操作失败'
    latest.value = { ok: false, message }
    return { ok: false, message }
  } finally {
    busy.value = ''
  }
}

function appendReplay(line: string): void {
  replayLog.value.push(line)
}

async function generateNext(): Promise<void> {
  await runStep('生成下一笔凭单', () => api.generateNext(actor.value))
}

async function actClaim408(): Promise<void> {
  const r = await runStep('甲领出 FP-408', () => api.claim('FP-408', '甲'))
  if (r) appendReplay(r.ok ? '✓ 甲领出 FP-408（领出不占额度）' : `✗ 领出 FP-408：${r.message}`)
}

async function actSubmit408(): Promise<void> {
  const r = await runStep('甲送审 FP-408', () => api.submit('FP-408', '甲', Number(fp408Amount.value)))
  if (r) appendReplay(r.ok ? `✓ 甲送审 FP-408（${fp408Amount.value}万）` : `✗ 送审 FP-408：${r.message}`)
}

async function actApprove408(): Promise<void> {
  const r = await runStep('批准核验 FP-408', () => api.approve('FP-408', '资金审批岗'))
  if (r) {
    appendReplay(r.ok ? `✓ FP-408 批准通过：${r.message}` : `✗ FP-408 超额驳回：${r.failure?.primary_cause ?? ''}｜缺口 ${r.failure?.shortfall_amount}万`)
  }
}

async function actPrecheck408(): Promise<void> {
  await runStep('FP-408 额度预检', () => api.precheck('FP-408', '资金审批岗'))
}

async function actCreateY(): Promise<void> {
  const r = await runStep('乙提交 15万', () => api.createVoucher({ amount: Number(yAmount.value), actor: '乙' }))
  if (r) appendReplay(r.ok ? `✓ 乙提交 ${r.voucher?.凭单编号}（${yAmount.value}万）进入审批` : `✗ 乙提交失败：${r.message}`)
}

async function actApproveY(): Promise<void> {
  const yVoucher = board.value?.vouchers.find(
    (v) => v.工程编号 === 'EN-831' && v.期次 === '一期' && String(v.经办人 ?? v.领出人) === '乙'
      && (v.status === '已送审' || v.status === '待领出'),
  )
  const no = yVoucher?.凭单编号
  if (!no) {
    latest.value = { ok: false, message: '未找到乙待批准的凭单，请先让乙提交申请' }
    return
  }
  const r = await runStep(`批准 ${no}`, () => api.approve(no, '资金审批岗'))
  if (r) appendReplay(r.ok ? `✓ 乙凭单 ${no}（${yAmount.value}万）先获批，占用额度` : `✗ 乙凭单 ${no} 批准失败：${r.message}`)
}

async function actReceipt407(): Promise<void> {
  const r = await runStep('补报 FP-407 回执', () => api.receipt('FP-407', {
    amount: Number(receiptAmount.value),
    receipt_no: receiptNo.value || undefined,
    actor: '银行回执补报',
  }))
  if (r) {
    appendReplay(r.ok ? `✓ 银行回执补报 ${r.receipt_no ?? ''}：${r.message}` : `✗ 回执补报失败：${r.message}`)
  }
}

async function actRowClaim(no: string): Promise<void> {
  await runStep(`领出 ${no}`, () => api.claim(no, actor.value))
}

async function actRowSubmit(no: string, amount: number | null): Promise<void> {
  await runStep(`送审 ${no}`, () => api.submit(no, actor.value, amount ?? undefined))
}

async function actRowApprove(no: string): Promise<void> {
  await runStep(`批准 ${no}`, () => api.approve(no, '资金审批岗'))
}

async function actRowReceipt(no: string): Promise<void> {
  await runStep(`补报回执 ${no}`, () => api.receipt(no, { actor: '银行回执补报' }))
}

async function actPrecheck(no: string): Promise<void> {
  await runStep(`预检 ${no}`, () => api.precheck(no, '资金审批岗'))
}

/** 一键按任务书顺序重放（每步独立记录，已完成的步骤会被接口幂等/状态校验拦截并记录）。 */
async function replayScenario(): Promise<void> {
  replayLog.value = []
  appendReplay('== 开始重演 EN-831 一期场景（建议在初始种子数据上执行） ==')
  await reload()
  const start = board.value?.target
  appendReplay(`初始看板：核签 ${fmt(start?.核签额度)} / 已到款 ${fmt(start?.已到款金额)} / 在途 ${fmt(start?.已批准未到账金额)} / 可再批准 ${fmt(start?.可再批准额度)} / 尚欠 ${fmt(start?.工程尚欠金额)}（万）`)

  // ① 甲领出 FP-408
  let r = await runStep('重演：甲领出 FP-408', () => api.claim('FP-408', '甲'))
  appendReplay(r?.ok ? '✓ ① 甲领出 FP-408 后暂不送审（额度不变）' : `✗ ① ${r?.message}`)

  // ② 乙提交 15 万（若已存在乙的 15 万凭单则复用）
  await reload()
  let yNo = board.value?.vouchers.find(
    (v) => v.工程编号 === 'EN-831' && v.期次 === '一期'
      && String(v.经办人 ?? v.领出人) === '乙' && Number(v.申请金额) === 15,
  )?.凭单编号
  if (!yNo) {
    r = await runStep('重演：乙提交 15万', () => api.createVoucher({ amount: 15, actor: '乙' }))
    yNo = r?.voucher?.凭单编号
    appendReplay(r?.ok ? `✓ ② 乙提交 ${yNo} 15万` : `✗ ② ${r?.message}`)
  } else {
    appendReplay(`• ② 乙的 15万凭单 ${yNo} 已存在，直接进入审批`)
  }

  // ③ 乙先批准
  if (yNo) {
    await reload()
    const yStatus = board.value?.vouchers.find((v) => v.凭单编号 === yNo)?.status
    if (yStatus === '已送审') {
      r = await runStep(`重演：批准乙 ${yNo}`, () => api.approve(yNo!, '资金审批岗'))
      appendReplay(r?.ok ? `✓ ③ 乙 ${yNo} 先获批：${r?.board ? `占用累计 ${fmt(r.board.已批准占用金额)}、可再批准 ${fmt(r.board.可再批准额度)}` : ''}`
        : `✗ ③ ${r?.message}`)
    } else {
      appendReplay(`• ③ 乙 ${yNo} 状态为 ${yStatus}，无需重复批准`)
    }
  }

  // ④ 甲送审 25 万
  await reload()
  const f408 = board.value?.vouchers.find((v) => v.凭单编号 === 'FP-408')
  if (f408 && (f408.status === '已领出' || f408.status === '审批驳回')) {
    r = await runStep('重演：甲送审 FP-408 25万', () => api.submit('FP-408', '甲', 25))
    appendReplay(r?.ok ? '✓ ④ 甲送审 FP-408（25万）' : `✗ ④ ${r?.message}`)
  } else {
    appendReplay(`• ④ FP-408 当前状态 ${f408?.status}，跳过送审`)
  }

  // ⑤ 甲批准核验 → 预期超额驳回
  r = await runStep('重演：甲 FP-408 批准核验', () => api.approve('FP-408', '资金审批岗'))
  if (!r?.ok) {
    appendReplay(`✗ ⑤ FP-408(25万) 超额被驳：主因=${r?.failure?.primary_cause ?? '—'}，可办=${fmt(r?.failure?.available_amount)}，缺口=${fmt(r?.failure?.shortfall_amount)}`)
    appendReplay(`   原因：${r?.message ?? '未知错误'}`)
  } else {
    appendReplay(`✓ ⑤ FP-408 意外获批（当前额度充足？）：${r.message}`)
  }

  // ⑥ 银行补报 FP-407 回执
  await reload()
  const p407 = board.value?.vouchers.find((v) => v.凭单编号 === 'FP-407')
  if (p407?.回执状态 !== '已回包') {
    r = await runStep('重演：补报 FP-407 回执', () => api.receipt('FP-407', {
      amount: 20, receipt_no: 'BK-20261204-407', actor: '银行回执补报',
    }))
    appendReplay(r?.ok ? `✓ ⑥ FP-407 20万回执回包，尚欠降至 ${fmt(r.board?.工程尚欠金额)} 万；冻结值不变=${r.frozen_intact}`
      : `✗ ⑥ ${r?.message}`)
  } else {
    appendReplay('• ⑥ FP-407 回执已回包，跳过补报')
  }

  // ⑦ 重核续办：甲改报 15 万（仅当 FP-408 仍处于驳回/已领出）
  await reload()
  const f408b = board.value?.vouchers.find((v) => v.凭单编号 === 'FP-408')
  if (f408b?.status === '审批驳回' || f408b?.status === '已领出') {
    r = await runStep('重演：甲改报15万重送审', () => api.submit('FP-408', '甲', 15))
    r = await runStep('重演：批准改报后的 FP-408', () => api.approve('FP-408', '资金审批岗'))
    appendReplay(r?.ok ? `✓ ⑦ 甲重核改报15万获批，本期有效拨付恰好 ${fmt(r.board?.本期有效拨付总额)} 万（封顶80）`
      : `✗ ⑦ 重核续办失败：${r?.message}`)
  } else {
    appendReplay(`• ⑦ FP-408 已处于 ${f408b?.status}，重核续办步骤跳过`)
  }

  await reload()
  const end = board.value?.target
  appendReplay(`== 重演结束：已到款 ${fmt(end?.已到款金额)} / 在途 ${fmt(end?.已批准未到账金额)} / 有效拨付 ${fmt(end?.本期有效拨付总额)} / 可再批准 ${fmt(end?.可再批准额度)} / 尚欠 ${fmt(end?.工程尚欠金额)}（万） ==`)
}

onMounted(reload)
</script>

<style scoped>
.fund-board :deep(.page-actions) {
  align-items: flex-end;
}
.actor-pick {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--muted);
}
.actor-pick select {
  min-height: 38px;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 6px 8px;
  font: inherit;
  background: #fff;
}
.kpi-row {
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
}
.kpi {
  border-top-width: 3px;
}
.kpi small {
  font-size: 13px;
  font-weight: 500;
  margin-left: 2px;
}
.kpi-sub {
  display: block;
  margin-top: 4px;
  font-size: 11px;
  color: var(--muted);
  line-height: 1.5;
}
.kpi-received { border-top-color: #1f6feb; }
.kpi-pending { border-top-color: #b7791f; }
.kpi-available { border-top-color: #2f855a; }
.kpi-available.kpi-zero { border-top-color: #b42318; }
.kpi-arrears { border-top-color: #b42318; }
.check-banner {
  background: #fff;
  border: 1px solid var(--border);
  border-left: 5px solid #2f855a;
  border-radius: 10px;
  padding: 14px 16px;
  margin: 14px 0;
}
.check-banner.bad { border-left-color: #b42318; }
.check-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 12px;
  flex-wrap: wrap;
}
.check-head h3 { margin: 0; font-size: 17px; }
.check-meta { font-size: 12px; color: var(--muted); }
.check-msg { margin: 8px 0 10px; font-size: 13px; line-height: 1.7; }
.check-numbers {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 13px;
  color: #344e40;
}
.check-numbers b { font-family: 'IBM Plex Mono', monospace; font-size: 15px; }
.check-numbers .hl {
  background: #dce9cc;
  border-radius: 6px;
  padding: 2px 10px;
  font-weight: 700;
}
.badge {
  display: inline-block;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  vertical-align: middle;
}
.badge-ok { background: #dce9cc; color: #163e32; }
.badge-bad { background: #fde2e0; color: #b42318; }
.target-badge { margin-left: 6px; }
.result-panel {
  border-radius: 10px;
  padding: 12px 16px;
  margin: 14px 0;
  border: 1px solid var(--border);
  background: #fff;
}
.result-ok { border-left: 5px solid #2f855a; }
.result-bad { border-left: 5px solid #b42318; background: #fdf6f5; }
.result-head { display: flex; gap: 12px; align-items: baseline; }
.result-voucher { font-size: 12px; color: var(--muted); }
.result-msg { margin: 6px 0; font-size: 13px; line-height: 1.7; }
.result-advice { margin: 4px 0 0; font-size: 12px; color: #8a5a00; }
.gate-codes { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0; }
.cause-tag {
  font-size: 12px;
  padding: 2px 10px;
  border-radius: 999px;
  background: #f0e6d2;
  color: #7a4d00;
  border: 1px solid #e0c98f;
}
.cause-code { background: #fde2e0; color: #b42318; border-color: #f3b4ae; font-family: monospace; }
.blocker-list { margin: 6px 0 0; padding-left: 18px; font-size: 12.5px; line-height: 1.8; }
.card {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
  margin: 14px 0;
}
.console-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
  gap: 14px;
}
.console-col {
  border: 1px dashed var(--border);
  border-radius: 8px;
  padding: 12px;
  background: #fafbf8;
}
.console-col h4 { margin: 0 0 10px; font-size: 13.5px; color: #344e40; }
.console-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: flex-end; }
.amount-input {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 11px;
  color: var(--muted);
}
.amount-input input {
  width: 92px;
  min-height: 38px;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 6px 8px;
  font: inherit;
}
.amount-input.receipt-no input { width: 170px; }
.replay-log {
  margin-top: 12px;
  background: #1e293b;
  color: #e2e8f0;
  border-radius: 8px;
  padding: 10px 14px;
  font-family: 'IBM Plex Mono', monospace;
  font-size: 12px;
  line-height: 1.7;
  max-height: 260px;
  overflow-y: auto;
}
.replay-log p { margin: 0; }
.log-ok { color: #bbf7d0; }
.log-bad { color: #fca5a5; }
.log-title { color: #fde68a; font-weight: 700; }
.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.received { color: #1d4ed8; font-weight: 600; }
.pending { color: #b7791f; font-weight: 600; }
.available { color: #2f855a; font-weight: 600; }
.arrears { color: #b42318; font-weight: 600; }
.target-row { background: #f1f7ee; }
.bucket-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(380px, 1fr));
  gap: 14px;
}
.bucket { margin: 14px 0; }
.bucket h3 { margin-top: 0; font-size: 15px; }
.bucket-received { border-top: 4px solid #1f6feb; }
.bucket-pending { border-top: 4px solid #b7791f; }
.frozen { color: #6b5b2e; font-variant-numeric: tabular-nums; }
.status-pill {
  display: inline-block;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 12px;
  white-space: nowrap;
  background: #eef2f7;
  color: #334155;
}
.st-待领出 { background: #eef2f7; color: #475569; }
.st-已领出 { background: #e0f2fe; color: #075985; }
.st-已送审 { background: #fef3c7; color: #92400e; }
.st-审批驳回 { background: #fde2e0; color: #b42318; }
.st-已批准 { background: #ffedd5; color: #9a3412; }
.st-已到账 { background: #dce9cc; color: #163e32; }
.ok-text { color: #2f855a; }
.bad-text { color: #b42318; }
.nowrap { white-space: nowrap; }
.event-scroll { max-height: 380px; }
.event-detail { min-width: 260px; white-space: normal; color: #475569; }
.isolation h3 { margin-top: 0; }
@media (max-width: 720px) {
  .bucket-grid { grid-template-columns: 1fr; }
  .check-head { flex-direction: column; gap: 4px; }
}
</style>
