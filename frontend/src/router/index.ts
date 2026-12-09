import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/',
      name: 'activate',
      component: () => import('../views/ActivateView.vue'),
    },
    {
      path: '/balance',
      name: 'balance',
      component: () => import('../views/BalanceView.vue'),
    },
    {
      path: '/topup',
      name: 'topup',
      component: () => import('../views/TopupView.vue'),
    },
    {
      path: '/transact',
      name: 'transact',
      component: () => import('../views/TransactView.vue'),
    },
    {
      path: '/multiply',
      name: 'multiply',
      component: () => import('../views/MultiplyView.vue'),
    },
    {
      path: '/history',
      name: 'history',
      component: () => import('../views/HistoryView.vue'),
    },
  ],
})

export default router
