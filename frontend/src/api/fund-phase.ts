/** 分期资金看板接口封装：金额单位均为万元。 */
import { request } from './client'

export interface OccupancyItem {
  凭单编号: string
  金额: number
  状态: string
  经办人?: string
  领出人?: string
  批准时间?: string
  回执状态?: string
  银行回执号?: string
  占用类型?: string
  cause?: string
  message?: string
}

export interface PhaseSummary {
  phase_id: number
  工程编号: string
  工程名称: string
  期次: string
  期次编号: string
  核签日期?: string
  核签人?: string
  金额单位: string
  核签额度: number
  已到款金额: number
  已批准未到账金额: number
  已批准占用金额: number
  已送审未批准金额: number
  可再批准额度: number
  工程尚欠金额: number
  本期有效拨付总额: number
  额度是否越界: boolean
  凭证: VoucherRow[]
  回执: ReceiptRow[]
  占用明细: OccupancyItem[]
  在途凭单: OccupancyItem[]
}

export interface FrozenSnapshot {
  核签期次: string
  工程编号: string
  期次: string
  金额: number
  当时欠款: number
}

export interface VoucherRow {
  id: number
  status: string
  凭单编号: string
  凭单类型?: string
  工程编号: string
  工程名称: string
  期次: string
  期次编号?: string
  申请金额: number | null
  批准金额: number
  到账金额: number
  金额单位?: string
  经办人?: string
  领出人?: string
  审批人?: string
  制单日期?: string
  制单时间?: string
  领出时间?: string
  送审时间?: string
  批准时间?: string
  到账时间?: string
  银行回执号?: string
  回执状态?: string
  核签期次?: string
  凭单金额?: number
  当时欠款?: number
  快照说明?: string
  来源?: string
  备注说明?: string
  最近核验编号?: string
  最近核验结果?: string
  审批意见?: string
  超额原因?: QuotaFailure
  frozen?: FrozenSnapshot
  voucher_no?: string
  amount?: number
}

export interface ReceiptRow {
  id: number
  回执编号: string
  凭单编号: string
  工程编号: string
  工程名称: string
  期次: string
  金额: number
  回执状态: string
  回包时间?: string
  报送人?: string
  备注说明?: string
}

export interface QuotaFailure {
  passed: boolean
  code: string
  primary_cause: string | null
  cause_codes: string[]
  message: string
  advice: string
  requested_amount: number
  cap_amount: number
  occupied_amount: number
  available_amount: number
  shortfall_amount: number
  blockers?: OccupancyItem[]
  other_voucher_occupants?: OccupancyItem[]
  bank_pending_amount?: number
}

export interface CheckRecord {
  id?: number
  核验编号: string
  status: string
  核验类型: string
  工程编号: string
  期次: string
  凭单编号: string
  申请金额: number
  核签额度: number
  已到款金额: number
  已批准未到账金额: number
  已批准占用金额: number
  可再批准额度: number
  实际可办额度: number
  本次申请金额: number
  本次申请可办: boolean
  批准后有效拨付?: number
  批准后剩余额度?: number | null
  在途占用明细?: OccupancyItem[]
  核验结论: string
  核验说明: string
  核验人: string
  核验时间: string
  超额原因?: unknown
}

export interface EventRow {
  id: number
  事件序号: number
  时间: string
  动作: string
  操作人: string
  凭单编号: string
  工程编号: string
  期次: string
  金额: number | null
  说明: string
  批准后占用合计?: number | null
  可再批准额度?: number | null
  工程尚欠?: number | null
}

export interface IsolationTrap {
  工程编号: string
  工程名称: string
  期次: string
  核签额度: number
  被排除到款金额: number
  被排除在途金额: number
  排除原因: string
  核对结论: string
}

export interface BoardResponse {
  ok: boolean
  generated_at: string
  amount_unit: string
  strict_key: string[]
  phases: PhaseSummary[]
  target: PhaseSummary
  isolation_traps: IsolationTrap[]
  seed_check: CheckRecord
  checks: CheckRecord[]
  events: EventRow[]
  vouchers: VoucherRow[]
  receipts: ReceiptRow[]
}

export interface ActionOutcome {
  ok: boolean
  message: string
  advice?: string
  voucher?: VoucherRow
  board?: PhaseSummary
  precheck?: QuotaFailure
  gate?: QuotaFailure
  check?: CheckRecord
  failure?: QuotaFailure
  receipt_no?: string
  frozen_intact?: boolean
  frozen_before?: FrozenSnapshot
  frozen_after?: FrozenSnapshot
  duplicate?: boolean
  generated?: boolean
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  const payload = (await response.json()) as T & { detail?: string }
  if (!response.ok) {
    throw new Error(payload.detail || `接口返回 ${response.status}`)
  }
  return payload
}

function post<T>(path: string, body: Record<string, unknown>): Promise<T> {
  return call<T>(path, { method: 'POST', body: JSON.stringify(body) })
}

export const fetchBoard = () => call<BoardResponse>('/api/fund-phase/dashboard')
export const fetchEvents = () => call<{ items: EventRow[]; total: number }>('/api/fund-phase/events')
export const fetchCheck = (no: string) => call<{ ok: boolean; check: CheckRecord }>(`/api/fund-phase/checks/${encodeURIComponent(no)}`)

export const api = {
  generateNext: (actor: string) =>
    post<ActionOutcome>('/api/fund-phase/generate-next', { project_code: 'EN-831', phase_name: '一期', actor }),
  createVoucher: (body: { amount: number; actor: string; remark?: string; submit?: boolean }) =>
    post<ActionOutcome>('/api/fund-phase/vouchers', {
      project_code: 'EN-831', phase_name: '一期', submit: true, ...body,
    }),
  claim: (no: string, actor: string) =>
    post<ActionOutcome>(`/api/fund-phase/vouchers/${encodeURIComponent(no)}/claim`, { actor }),
  submit: (no: string, actor: string, amount?: number) =>
    post<ActionOutcome>(`/api/fund-phase/vouchers/${encodeURIComponent(no)}/submit`, { actor, amount }),
  precheck: (no: string, actor: string) =>
    post<ActionOutcome>(`/api/fund-phase/vouchers/${encodeURIComponent(no)}/precheck`, { actor }),
  approve: (no: string, actor: string) =>
    post<ActionOutcome>(`/api/fund-phase/vouchers/${encodeURIComponent(no)}/approve`, { actor }),
  receipt: (no: string, body: { amount?: number; receipt_no?: string; actor: string; at?: string }) =>
    post<ActionOutcome>(`/api/fund-phase/vouchers/${encodeURIComponent(no)}/receipt`, body),
}
