import { createRouter, createWebHashHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const adminHome = { name: 'overview' }
const userHome = { name: 'access-denied' }
const userAllowedRoutes = new Set(['access-denied'])

const router = createRouter({
  history: createWebHashHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/Login.vue'),
      meta: { requiresAuth: false },
    },
    {
      path: '/',
      component: () => import('@/layouts/AppShell.vue'),
      meta: { requiresAuth: true },
      children: [
        {
          path: '',
          name: 'overview',
          component: () => import('@/views/Overview.vue'),
          meta: { adminOnly: true },
        },
        {
          path: 'accounts',
          name: 'accounts',
          component: () => import('@/views/Accounts.vue'),
          meta: { adminOnly: true },
        },
        {
          path: 'account-data',
          name: 'account-data',
          component: () => import('@/views/AccountData.vue'),
          meta: { adminOnly: true },
        },
        {
          path: 'batch-login',
          redirect: { name: 'accounts', query: { drawer: 'protocol-login' } },
        },
        {
          path: 'proxy',
          name: 'proxy',
          component: () => import('@/views/Proxy.vue'),
          meta: { adminOnly: true },
        },
        {
          path: 'access-denied',
          name: 'access-denied',
          component: () => import('@/views/AccessDenied.vue'),
          meta: {},
        },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: adminHome },
  ],
})

router.beforeEach(async (to) => {
  const authStore = useAuthStore()

  if (to.name === 'login') {
    if (authStore.isLoggedIn) {
      return authStore.isUser ? userHome : adminHome
    }
    const loggedIn = await authStore.checkAuth()
    if (loggedIn) {
      return authStore.isUser ? userHome : adminHome
    }
    return true
  }

  const requiresAuth = to.matched.some((record) => record.meta.requiresAuth !== false)
  if (!requiresAuth) return true

  const loggedIn = authStore.isLoggedIn || await authStore.checkAuth()
  if (!loggedIn) {
    return { name: 'login', query: { redirect: to.fullPath || '/' } }
  }

  if (authStore.isUser && !userAllowedRoutes.has(String(to.name || ''))) return userHome

  const requiresAdmin = to.matched.some((record) => record.meta.adminOnly)
  if (requiresAdmin && !authStore.isAdmin) return userHome

  void authStore.checkAuth()
  return true
})

export default router
