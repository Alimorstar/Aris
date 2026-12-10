import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      redirect: '/chains',
    },
    {
      path: '/chains',
      name: 'ChainList',
      component: () => import('@/views/ChainList.vue'),
    },
    {
      path: '/chains/:id',
      name: 'ChainEditor',
      component: () => import('@/views/ChainEditor.vue'),
    },
    {
      path: '/monitor',
      name: 'Monitor',
      component: () => import('@/views/Monitor.vue'),
    },
    {
      path: '/history',
      name: 'History',
      component: () => import('@/views/History.vue'),
    },
    {
      path: '/settings',
      name: 'Settings',
      component: () => import('@/views/Settings.vue'),
    },
  ],
})

export default router
