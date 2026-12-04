import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import RiskDashboard from '@/views/RiskDashboard.vue'
import FundPhaseDashboard from '@/views/FundPhaseDashboard.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/risk', name: 'risk', component: RiskDashboard },
    { path: '/fund-phase', name: 'fund-phase', component: FundPhaseDashboard },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router