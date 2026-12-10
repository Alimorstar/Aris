<template>
  <div class="history-view">
    <header class="view-header">
      <h1 class="view-title">历史记录</h1>
      <el-button :icon="'Refresh'" @click="refresh">刷新</el-button>
    </header>

    <el-card>
      <el-table :data="history" style="width: 100%">
        <el-table-column prop="chain_name" label="任务链" width="200" />
        <el-table-column prop="state" label="状态" width="120">
          <template #default="{ row }">
            <el-tag :type="getStateType(row.state)" size="small">
              {{ row.state }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="started_at" label="开始时间" width="180">
          <template #default="{ row }">
            {{ formatTime(row.started_at) }}
          </template>
        </el-table-column>
        <el-table-column prop="finished_at" label="结束时间" width="180">
          <template #default="{ row }">
            {{ row.finished_at ? formatTime(row.finished_at) : '-' }}
          </template>
        </el-table-column>
        <el-table-column prop="run_id" label="运行 ID" show-overflow-tooltip>
          <template #default="{ row }">
            <code style="font-size: 12px; color: var(--color-text-tertiary)">
              {{ row.run_id }}
            </code>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import * as api from '@/utils/api'
import type { HistoryEntry } from '@/types'

const history = ref<HistoryEntry[]>([])

function getStateType(state: string) {
  if (state === 'completed') return 'success'
  if (state === 'failed') return 'danger'
  if (state === 'stopped') return 'warning'
  return 'info'
}

function formatTime(ts: string) {
  try {
    return new Date(ts).toLocaleString('zh-CN')
  } catch {
    return ts
  }
}

async function refresh() {
  history.value = await api.getHistory()
}

onMounted(() => {
  refresh()
})
</script>

<style scoped>
.history-view {
  padding: var(--spacing-xl);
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
</style>
