<template>
  <div class="app-shell">
    <!-- 左侧导航 -->
    <aside class="sidebar">
      <div class="logo">
        <svg viewBox="0 0 24 24" width="28" height="28" fill="none">
          <path d="M4 7h16M4 12h16M4 17h10" stroke="var(--color-brand)" stroke-width="2.5" stroke-linecap="round"/>
        </svg>
        <span class="logo-text">Aris 2</span>
      </div>
      <nav class="nav">
        <router-link to="/chains" class="nav-item" active-class="active">
          <SvgIcon name="chain" :size="18" />
          <span>任务链</span>
        </router-link>
        <router-link to="/monitor" class="nav-item" active-class="active">
          <SvgIcon name="monitor" :size="18" />
          <span>运行监控</span>
        </router-link>
        <router-link to="/history" class="nav-item" active-class="active">
          <SvgIcon name="history" :size="18" />
          <span>历史记录</span>
        </router-link>
        <router-link to="/settings" class="nav-item" active-class="active">
          <SvgIcon name="settings" :size="18" />
          <span>设置</span>
        </router-link>
      </nav>
      <div class="sidebar-footer">
        <div class="connection-status" :class="{ connected: conn.connected }">
          <span class="status-dot"></span>
          <span class="status-text">{{ conn.connected ? '已连接' : '未连接' }}</span>
        </div>
      </div>
      <router-view name="side" />
    </aside>

    <!-- 主内容区 -->
    <main class="main-content">
      <router-view />
    </main>
  </div>
</template>

<script setup lang="ts">
import { onMounted } from 'vue'
import { useConnectionStore } from '@/stores/connection'
import SvgIcon from '@/components/common/SvgIcon.vue'

const conn = useConnectionStore()

onMounted(() => {
  conn.connect()
})
</script>

<style scoped>
.app-shell {
  display: flex;
  height: 100vh;
}

.sidebar {
  width: 200px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  background: var(--color-bg-secondary);
  border-right: 1px solid var(--color-border);
}

.logo {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 16px;
  border-bottom: 1px solid var(--color-border);
}

.logo-text {
  font-size: 16px;
  font-weight: 600;
  color: var(--color-text-primary);
}

.nav {
  flex: 1;
  padding: 12px 8px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  color: var(--color-text-secondary);
  text-decoration: none;
  font-size: 14px;
  transition: background var(--transition-fast), color var(--transition-fast);
}

.nav-item:hover {
  background: var(--color-bg-tertiary);
  color: var(--color-text-primary);
}

.nav-item.active {
  background: rgba(64, 158, 255, 0.15);
  color: var(--color-brand);
}

.sidebar-footer {
  padding: 12px 16px;
  border-top: 1px solid var(--color-border);
}

.connection-status {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--color-text-tertiary);
}

.connection-status .status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--color-danger);
}

.connection-status.connected .status-dot {
  background: var(--color-success);
}

.main-content {
  flex: 1;
  overflow-y: auto;
  background: var(--color-bg-primary);
  position: relative;
}
</style>