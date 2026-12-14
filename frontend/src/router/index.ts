import { createRouter, createWebHistory } from 'vue-router'
import { captureInvitation } from '@/modules/organizations/invitation'
import { safeReturnPath, postLoginDestination } from '@/modules/identity/returnTarget'
import { useSessionStore } from '@/modules/identity/session'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/register',
      name: 'register',
      component: () => import('@/modules/identity/RegisterView.vue'),
    },
    {
      path: '/',
      name: 'overview',
      redirect: '/analysis',
      meta: { requiresAuth: true },
    },
    {
      path: '/analysis/:id?',
      alias: '/chat/:id?',
      name: 'analysis',
      component: () => import('@/modules/analysis/AnalysisView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/reports/:id?',
      name: 'reports',
      component: () => import('@/modules/reports/ReportsView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/runs/:id?',
      name: 'runs',
      component: () => import('@/modules/runs/RunsView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/evaluations/:id?',
      name: 'evaluations',
      component: () => import('@/modules/evaluations/EvaluationsView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/datasets',
      name: 'datasets',
      component: () => import('@/modules/datasets/DatasetsView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/dashboards/:id?',
      name: 'dashboards',
      component: () => import('@/modules/dashboards/DashboardsView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/workflows',
      name: 'workflows',
      component: () => import('@/modules/workflows/WorkflowsView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/sources',
      name: 'sources',
      component: () => import('@/modules/sources/SourcesView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/knowledge',
      name: 'knowledge',
      component: () => import('@/modules/knowledge/KnowledgeView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/teams',
      name: 'teams',
      component: () => import('@/modules/organizations/TeamsView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/settings',
      name: 'settings',
      component: () => import('@/modules/settings/SettingsView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/login',
      name: 'login',
      component: () => import('@/modules/identity/LoginView.vue'),
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

router.beforeEach(async (to) => {
  if (captureInvitation(to.hash)) return { path: to.path, query: to.query, hash: '', replace: true }
  if (!to.meta.requiresAuth && to.path !== '/register') return true
  const session = useSessionStore()
  await session.restore()
  if (to.path === '/register')
    return session.user ? { path: postLoginDestination(to.query.returnTo) } : true
  if (!session.user) {
    const target = safeReturnPath(to.fullPath)
    return { path: '/login', query: target ? { returnTo: target } : {} }
  }
  return true
})

export default router
