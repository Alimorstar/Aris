<template>
  <div class="monitor-view">
    <header class="view-header">
      <h1 class="view-title">运行监控</h1>
      <el-button :icon="'Refresh'" @click="refresh">刷新</el-button>
    </header>

    <div class="status-overview">
      <el-card shadow="never">
        <div class="stat-card">
          <SvgIcon name="play" :size="32" color="var(--color-success)" />
          <div>
            <div class="stat-value">{{ runningCount }}</div>
            <div class="stat-label">运行中</div>
          </div>
        </div>
      </el-card>
    </div>

    <div v-if="runningChains.length > 0" class="running-list">
      <h2 class="section-title">正在运行的任务链</h2>
      <el-card v-for="item in runningChains" :key="item.chain_id" class="running-card">
        <div class="running-header">
          <div class="chain-info">
            <h3>{{ item.chain_name }}</h3>
            <span class="run-id">{{ item.run_id }}</span>
          </div>
          <el-button size="small" type="danger" @click="stopChain(item.chain_id)">
            停止
          </el-button>
        </div>
        <div class="running-state">
          <el-progress :percentage="50" :indeterminate="true" />
          <span class="state-text">{{ item.state || '运行中' }}</span>
        </div>
      </el-card>
    </div>

    <div v-else class="empty-monitor">
      <SvgIcon name="monitor" :size="80" color="var(--color-text-tertiary)" />
      <p>当前没有运行中的任务链</p>
    </div>

    <!-- 实时日志 -->
    <div class="logs-section">
      <div class="section-header">
        <h2 class="section-title">实时日志</h2>
        <el-button size="small" @click="clearLogs">清空</el-button>
      </div>
      <el-card class="logs-container">
        <div v-if="logs.length === 0" class="logs-empty">暂无日志</div>
        <div v-else class="logs-list">
          <div
            v-for="(log, idx) in logs"
            :key="idx"
            class="log-entry"
            :class="`level-${log.level}`"
          >
            <span class="log-time">{{ formatLogTime(log.ts) }}</span>
            <span class="log-level">{{ log.level.toUpperCase() }}</span>
            <span class="log-msg">{{ log.msg }}</span>
          </div>
        </div>
      </el-card>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { ElMessage } from 'element-plus'
import { useRuntimeStore } from '@/stores/runtime'
import { useLogsStore } from '@/stores/logs'
import SvgIcon from '@/components/common/SvgIcon.vue'

const runtimeStore = useRuntimeStore()
const logsStore = useLogsStore()

const status = computed(() => runtimeStore.status)
const runningChains = computed(() => status.value?.running || [])
const runningCount = computed(() => runningChains.value.length)
const logs = computed(() => logsStore.logs)

let refreshTimer: number | null = null

async function refresh() {
  await Promise.all([
    runtimeStore.fetchStatus(),
    logsStore.fetchLogs({ n: 100 })
  ])
}

async function stopChain(id: string) {
  try {
    await runtimeStore.stop(id)
    ElMessage.success('已请求停止')
    await refresh()
  } catch (err) {
    ElMessage.error('停止失败: ' + err)
  }
}

function clearLogs() {
  logsStore.clearLogs()
}

function formatLogTime(ts: number) {
  const d = new Date(ts * 1000)
  return d.toLocaleTimeString('zh-CN', { hour12: false })
}

onMounted(() => {
  refresh()
  // 每 3 秒刷新一次
  refreshTimer = window.setInterval(refresh, 3000)
})

onUnmounted(() => {
  if (refreshTimer) clearInterval(refreshTimer)
})
</script>

<style scoped>
.monitor-view {
  padding: var(--spacing-xl);
  min-height: 100vh;
}

.view-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--spacing-xl);
}

.view-title {
  font-size: 24px;
  font-weight: 600;
  color: var(--color-text-primary);
}

.status-overview {
  margin-bottom: var(--spacing-xl);
}

.stat-card {
  display: flex;
  align-items: center;
  gap: 16px;
}

.stat-value {
  font-size: 32px;
  font-weight: 700;
  color: var(--color-success);
}

.stat-label {
  font-size: 14px;
  color: var(--color-text-secondary);
}

.section-title {
  font-size: 18px;
  font-weight: 600;
  color: var(--color-text-primary);
  margin-bottom: 16px;
}

.running-list {
  margin-bottom: var(--spacing-xl);
}

.running-card {
  margin-bottom: 12px;
}

.running-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
}

.chain-info h3 {
  font-size: 16px;
  font-weight: 600;
  color: var(--color-text-primary);
  margin-bottom: 4px;
}

.run-id {
  font-size: 12px;
  font-family: var(--font-mono);
  color: var(--color-text-tertiary);
}

.running-state {
  display: flex;
  align-items: center;
  gap: 12px;
}

.state-text {
  font-size: 13px;
  color: var(--color-text-secondary);
}

.empty-monitor {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 16px;
  padding: 80px 20px;
  color: var(--color-text-secondary);
}

.logs-section {
  margin-top: var(--spacing-xl);
}

.section-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
}

.logs-container {
  max-height: 500px;
  overflow-y: auto;
}

.logs-empty {
  padding: 40px;
  text-align: center;
  color: var(--color-text-tertiary);
}

.logs-list {
  font-family: var(--font-mono);
  font-size: 12px;
}

.log-entry {
  display: flex;
  gap: 12px;
  padding: 6px 12px;
  border-left: 3px solid transparent;
}

.log-entry:hover {
  background: var(--color-bg-tertiary);
}

.log-entry.level-info {
  border-left-color: var(--color-info);
}

.log-entry.level-warn {
  border-left-color: var(--color-warning);
}

.log-entry.level-error {
  border-left-color: var(--color-danger);
}

.log-time {
  color: var(--color-text-tertiary);
  min-width: 80px;
}

.log-level {
  min-width: 50px;
  font-weight: 600;
}

.log-entry.level-info .log-level {
  color: var(--color-info);
}

.log-entry.level-warn .log-level {
  color: var(--color-warning);
}

.log-entry.level-error .log-level {
  color: var(--color-danger);
}

.log-msg {
  flex: 1;
  color: var(--color-text-primary);
}
</style>
