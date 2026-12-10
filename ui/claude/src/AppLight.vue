<template>
  <div class="app-shell-light" data-theme="light">
    <!-- 顶部导航栏 -->
    <header class="topbar">
      <div class="topbar-left">
        <div class="logo">
          <svg viewBox="0 0 32 32" width="32" height="32" fill="none">
            <circle cx="16" cy="16" r="14" stroke="var(--color-brand)" stroke-width="2.5"/>
            <path d="M12 10 L16 14 L20 10" stroke="var(--color-brand)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
            <path d="M12 18 L16 22 L20 18" stroke="var(--color-brand)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
          </svg>
          <div class="logo-info">
            <span class="logo-title">Aris 2</span>
            <span class="logo-subtitle">任务链调度器</span>
          </div>
        </div>
      </div>

      <nav class="topbar-nav">
        <router-link to="/chains" class="nav-link" active-class="active">
          <SvgIcon name="chain" :size="18" />
          <span>任务链</span>
        </router-link>
        <router-link to="/monitor" class="nav-link" active-class="active">
          <SvgIcon name="monitor" :size="18" />
          <span>运行监控</span>
        </router-link>
        <router-link to="/history" class="nav-link" active-class="active">
          <SvgIcon name="history" :size="18" />
          <span>历史记录</span>
        </router-link>
        <router-link to="/settings" class="nav-link" active-class="active">
          <SvgIcon name="settings" :size="18" />
          <span>设置</span>
        </router-link>
      </nav>

      <div class="topbar-right">
        <div class="connection-pill" :class="{ connected: conn.connected }">
          <span class="pill-dot"></span>
          <span class="pill-text">{{ conn.connected ? '已连接' : '未连接' }}</span>
        </div>
        <button class="theme-toggle" @click="toggleTheme" title="切换主题">
          <SvgIcon :name="isDark ? 'sun' : 'moon'" :size="18" />
        </button>
      </div>
    </header>

    <!-- 主内容区 -->
    <main class="main-content-light">
      <div class="content-wrapper">
        <router-view />
      </div>
    </main>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useConnectionStore } from '@/stores/connection'
import SvgIcon from '@/components/common/SvgIcon.vue'

const conn = useConnectionStore()
const isDark = ref(false)

function toggleTheme() {
  isDark.value = !isDark.value
  document.documentElement.setAttribute('data-theme', isDark.value ? 'dark' : 'light')
  localStorage.setItem('theme', isDark.value ? 'dark' : 'light')
}

onMounted(() => {
  conn.connect()
  const savedTheme = localStorage.getItem('theme') || 'light'
  isDark.value = savedTheme === 'dark'
  document.documentElement.setAttribute('data-theme', savedTheme)
})
</script>

<style scoped>
.app-shell-light {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: var(--color-bg-primary);
}

.topbar {
  height: 64px;
  display: flex;
  align-items: center;
  padding: 0 var(--spacing-xl);
  background: var(--color-bg-secondary);
  border-bottom: 1px solid var(--color-border);
  box-shadow: var(--shadow-sm);
  position: sticky;
  top: 0;
  z-index: 100;
}

.topbar-left {
  flex-shrink: 0;
  margin-right: var(--spacing-2xl);
}

.logo {
  display: flex;
  align-items: center;
  gap: 12px;
}

.logo-info {
  display: flex;
  flex-direction: column;
  line-height: 1.2;
}

.logo-title {
  font-size: 18px;
  font-weight: 700;
  color: var(--color-text-primary);
  letter-spacing: -0.02em;
}

.logo-subtitle {
  font-size: 11px;
  font-weight: 500;
  color: var(--color-text-tertiary);
  letter-spacing: 0.03em;
}

.topbar-nav {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 4px;
}

.nav-link {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 16px;
  border-radius: var(--radius-sm);
  color: var(--color-text-secondary);
  text-decoration: none;
  font-size: 14px;
  font-weight: 500;
  transition: all var(--transition-fast);
  position: relative;
}

.nav-link:hover {
  background: var(--color-bg-tertiary);
  color: var(--color-text-primary);
}

.nav-link.active {
  color: var(--color-brand);
  background: rgba(124, 58, 237, 0.08);
}

.nav-link.active::after {
  content: '';
  position: absolute;
  bottom: -1px;
  left: 16px;
  right: 16px;
  height: 2px;
  background: var(--color-brand);
  border-radius: 2px 2px 0 0;
}

.topbar-right {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 12px;
  margin-left: var(--spacing-xl);
}

.connection-pill {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 20px;
  background: var(--color-bg-tertiary);
  font-size: 13px;
  font-weight: 500;
  color: var(--color-text-tertiary);
  transition: all var(--transition-fast);
}

.connection-pill.connected {
  background: rgba(16, 185, 129, 0.1);
  color: var(--color-success);
}

.pill-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--color-danger);
  transition: background var(--transition-fast);
}

.connection-pill.connected .pill-dot {
  background: var(--color-success);
  box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.2);
}

.theme-toggle {
  width: 36px;
  height: 36px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-secondary);
  cursor: pointer;
  transition: all var(--transition-fast);
}

.theme-toggle:hover {
  background: var(--color-bg-tertiary);
  color: var(--color-text-primary);
}

.main-content-light {
  flex: 1;
  overflow-y: auto;
  background: var(--color-bg-primary);
}

.content-wrapper {
  max-width: 1400px;
  margin: 0 auto;
  padding: var(--spacing-xl);
  min-height: 100%;
}
</style>