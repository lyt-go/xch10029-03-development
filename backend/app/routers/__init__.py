"""业务路由汇总：分期资金看板专用路由在前，通用资源路由在后。

注意：fund_phase 中字面路径 /api/fund_voucher/{id}/actions 必须先于
resource 的动态 /api/{module}/{entry_id}/actions 注册，因此排在 ROUTERS 首位。
"""
from __future__ import annotations

from app.routers import fund_phase, resource

ROUTERS = [fund_phase, resource]
