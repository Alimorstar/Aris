<template>
  <div class="settings-view">
    <header class="view-header">
      <h1 class="view-title">设置</h1>
    </header>

    <el-card>
      <template #header>
        <span>外观</span>
      </template>
      <div class="setting-item">
        <div class="setting-info">
          <div class="setting-label">界面布局</div>
          <div class="setting-desc">选择不同的导航布局和视觉风格</div>
        </div>
        <div class="setting-value">
          <el-segmented v-model="layoutPreference" :options="layoutOptions" @change="changeLayout" />
        </div>
      </div>
    </el-card>

    <el-card style="margin-top: 20px">
      <template #header>
        <span>连接状态</span>
      </template>
      <div class="setting-item">
        <div class="setting-label">后端连接</div>
        <div class="setting-value">
          <el-tag :type="conn.connected ? 'success' : 'danger'">
            {{ conn.connected ? '已连接' : '未连接' }}
          </el-tag>
          <el-button
            v-if="!conn.connected"
            size="small"
            type="primary"
            @click="reconnect"
            :loading="conn.connecting"
          >
            重新连接
          </el-button>
        </div>
      </div>

      <div v-if="conn.backendInfo" class="setting-item">
        <div class="setting-label">后端版本</div>
        <div class="setting-value">
          {{ conn.backendInfo.version }}
        </div>
      </div>

      <div v-if="conn.backendInfo" class="setting-item">
        <div class="setting-label">协议版本</div>
        <div class="setting-value">
          v{{ conn.backendInfo.ipc_version || 'Unknown' }}
        </div>
      </div>

      <div v-if="conn.backendInfo" class="setting-item">
        <div class="setting-label">写权限</div>
        <div class="setting-value">
          <el-tag :type="conn.backendInfo.allow_write ? 'success' : 'warning'">
            {{ conn.backendInfo.allow_write ? '可写' : '只读' }}
          </el-tag>
        </div>
      </div>
    </el-card>

    <el-card style="margin-top: 20px">
      <template #header>
        <span>关于</span>
      </template>
      <div class="about-info">
        <h2>Aris 2 · 任务链调度器</h2>
        <p>前端版本: 2.0.0</p>
        <p>基于 Tauri 2 + Vue 3 + TypeScript</p>
        <p class="layout-hint">当前布局: {{ layoutPreference === 'dark' ? '深色主题 · 侧边栏' : '浅色主题 · 顶部栏' }}</p>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useConnectionStore } from '@/stores/connection'

const conn = useConnectionStore()

const layoutOptions = [
  { label: '深色 · 侧边栏', value: 'dark' },
  { label: '浅色 · 顶部栏', value: 'light' },
]

const layoutPreference = ref<'dark' | 'light'>('dark')

onMounted(() => {
  const saved = localStorage.getItem('aris2-layout') || 'dark'
  layoutPreference.value = saved as 'dark' | 'light'
})

async function changeLayout(value: 'dark' | 'light') {
  try {
    await ElMessageBox.confirm(
      '切换布局需要重新加载应用，确认继续吗？',
      '切换布局',
      { type: 'info' }
    )
    localStorage.setItem('aris2-layout', value)
    window.location.reload()
  } catch {
    // 用户取消，恢复原值
    layoutPreference.value = layoutPreference.value === 'dark' ? 'light' : 'dark'
  }
}

async function reconnect() {
  try {
    await conn.connect()
    ElMessage.success('连接成功')
  } catch {
    ElMessage.error('连接失败: ' + conn.error)
  }
}
</script>

<style scoped>
.settings-view {
  padding: var(--spacing-xl);
}

.view-header {
  margin-bottom: var(--spacing-xl);
}

.view-title {
  font-size: 24px;
  font-weight: 600;
  color: var(--color-text-primary);
}

.setting-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 16px 0;
  border-bottom: 1px solid var(--color-border);
}

.setting-item:last-child {
  border-bottom: none;
}

.setting-info {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.setting-label {
  font-weight: 500;
  color: var(--color-text-primary);
}

.setting-desc {
  font-size: 13px;
  color: var(--color-text-tertiary);
}

.setting-value {
  display: flex;
  align-items: center;
  gap: 12px;
  color: var(--color-text-secondary);
}

.about-info {
  text-align: center;
  padding: 20px;
}

.about-info h2 {
  font-size: 20px;
  font-weight: 600;
  color: var(--color-text-primary);
  margin-bottom: 16px;
}

.about-info p {
  margin: 8px 0;
  color: var(--color-text-secondary);
}

.about-info .layout-hint {
  margin-top: 16px;
  padding: 8px 16px;
  border-radius: var(--radius-sm);
  background: var(--color-bg-tertiary);
  color: var(--color-brand);
  font-size: 13px;
  display: inline-block;
}
</style>