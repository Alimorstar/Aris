<template>
  <div class="chain-list-view">
    <!-- 顶部操作栏 -->
    <header class="view-header">
      <div class="header-left">
        <h1 class="view-title">任务链</h1>
        <span class="count-badge">{{ chains.length }} 条</span>
      </div>
      <div class="header-actions">
        <el-input
          v-model="searchText"
          placeholder="搜索任务链..."
          clearable
          style="width: 240px"
          :prefix-icon="'Search'"
        />
        <el-button :icon="'Refresh'" @click="reload">刷新</el-button>
        <el-button type="primary" :icon="'Plus'" @click="createNew">新建任务链</el-button>
      </div>
    </header>

    <!-- 链列表 -->
    <div class="chain-grid">
      <div v-if="loading" class="loading-state">
        <el-icon class="is-loading"><Loading /></el-icon>
        <span>加载中...</span>
      </div>
      
      <div v-else-if="filteredChains.length === 0" class="empty-state">
        <SvgIcon name="chain" :size="64" color="var(--color-text-tertiary)" />
        <p>{{ searchText ? '未找到匹配的任务链' : '还没有任务链' }}</p>
        <el-button v-if="!searchText" type="primary" @click="createNew">创建第一条任务链</el-button>
      </div>

      <el-card
        v-for="chain in filteredChains"
        :key="chain.id"
        class="chain-card"
        shadow="hover"
      >
        <div class="card-header">
          <h3 class="chain-name">{{ chain.name }}</h3>
          <el-tag v-if="chain.kind === 'temp'" size="small" type="info">临时</el-tag>
          <el-tag v-if="!chain.enabled" size="small" type="warning">已禁用</el-tag>
        </div>

        <div class="card-meta">
          <div class="meta-item">
            <SvgIcon name="node" :size="14" />
            <span>{{ chain.task_count }} 任务 · {{ chain.node_count }} 节点</span>
          </div>
          <div v-if="chain.schedule" class="meta-item">
            <SvgIcon name="schedule" :size="14" />
            <span>{{ formatSchedule(chain.schedule) }}</span>
          </div>
          <div v-if="chain.next_run" class="meta-item">
            <span class="label">下次运行:</span>
            <span class="value">{{ formatTime(chain.next_run) }}</span>
          </div>
        </div>

        <div v-if="chain.running" class="running-indicator">
          <div class="pulse-dot"></div>
          <span>运行中</span>
        </div>

        <div class="card-actions">
          <el-button
            v-if="!chain.running"
            size="small"
            type="success"
            :icon="'VideoPlay'"
            @click="run(chain.id)"
          >
            运行
          </el-button>
          <el-button
            v-else
            size="small"
            type="danger"
            :icon="'VideoPause'"
            @click="stop(chain.id)"
          >
            停止
          </el-button>
          <el-button size="small" :icon="'Edit'" @click="edit(chain.id)">编辑</el-button>
          <el-dropdown @command="handleCommand($event, chain.id)">
            <el-button size="small" :icon="'More'" />
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="duplicate">复制</el-dropdown-item>
                <el-dropdown-item command="export">导出</el-dropdown-item>
                <el-dropdown-item command="history">查看历史</el-dropdown-item>
                <el-dropdown-item divided command="delete" style="color: var(--color-danger)">
                  删除
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-card>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useChainsStore } from '@/stores/chains'
import { useRuntimeStore } from '@/stores/runtime'
import SvgIcon from '@/components/common/SvgIcon.vue'
import type { ChainSummary } from '@/types'

const router = useRouter()
const chainsStore = useChainsStore()
const runtimeStore = useRuntimeStore()

const searchText = ref('')
const loading = computed(() => chainsStore.loading)
const chains = computed(() => chainsStore.chains)

const filteredChains = computed(() => {
  if (!searchText.value) return chains.value
  const text = searchText.value.toLowerCase()
  return chains.value.filter(c => 
    c.name.toLowerCase().includes(text) || 
    c.id.toLowerCase().includes(text)
  )
})

function formatSchedule(schedule: { mode: string }) {
  const modes: Record<string, string> = {
    manual: '手动触发',
    once: '单次运行',
    daily: '每日运行',
    interval: '定时运行',
  }
  return modes[schedule.mode] || schedule.mode
}

function formatTime(ts: string) {
  try {
    return new Date(ts).toLocaleString('zh-CN', {
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return ts
  }
}

async function reload() {
  await chainsStore.fetchChains()
  ElMessage.success('已刷新')
}

async function run(id: string) {
  try {
    await runtimeStore.run(id)
    ElMessage.success('已触发运行')
    await chainsStore.fetchChains()
  } catch (err) {
    ElMessage.error('运行失败: ' + err)
  }
}

async function stop(id: string) {
  try {
    await runtimeStore.stop(id)
    ElMessage.success('已请求停止')
    await chainsStore.fetchChains()
  } catch (err) {
    ElMessage.error('停止失败: ' + err)
  }
}

function edit(id: string) {
  router.push(`/chains/${id}`)
}

function createNew() {
  router.push('/chains/new')
}

async function handleCommand(cmd: string, id: string) {
  if (cmd === 'delete') {
    try {
      await ElMessageBox.confirm('确定要删除这条任务链吗？', '确认删除', {
        type: 'warning',
      })
      await chainsStore.removeChain(id)
      ElMessage.success('已删除')
      await chainsStore.fetchChains()
    } catch {
      // cancelled
    }
  } else {
    ElMessage.info(`功能 "${cmd}" 开发中`)
  }
}

onMounted(() => {
  chainsStore.fetchChains()
})
</script>

<style scoped>
.chain-list-view {
  padding: var(--spacing-xl);
  min-height: 100vh;
}

.view-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--spacing-xl);
}

.header-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.view-title {
  font-size: 24px;
  font-weight: 600;
  color: var(--color-text-primary);
}

.count-badge {
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  background: var(--color-bg-tertiary);
  font-size: 12px;
  color: var(--color-text-secondary);
}

.header-actions {
  display: flex;
  gap: 12px;
}

.chain-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(380px, 1fr));
  gap: var(--spacing-lg);
}

.loading-state,
.empty-state {
  grid-column: 1 / -1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 16px;
  padding: 80px 20px;
  color: var(--color-text-secondary);
}

.chain-card {
  position: relative;
  border: 1px solid var(--color-border);
  transition: border-color var(--transition-fast);
}

.chain-card:hover {
  border-color: var(--color-brand);
}

.card-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

.chain-name {
  flex: 1;
  font-size: 16px;
  font-weight: 600;
  color: var(--color-text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.card-meta {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 12px;
  font-size: 13px;
  color: var(--color-text-secondary);
}

.meta-item {
  display: flex;
  align-items: center;
  gap: 6px;
}

.meta-item .label {
  color: var(--color-text-tertiary);
}

.running-indicator {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 12px 0;
  padding: 6px 10px;
  border-radius: var(--radius-sm);
  background: rgba(103, 194, 58, 0.1);
  color: var(--color-success);
  font-size: 13px;
  font-weight: 500;
}

.pulse-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--color-success);
  animation: pulse 1.5s ease-in-out infinite;
}

@keyframes pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.5; transform: scale(1.2); }
}

.card-actions {
  display: flex;
  gap: 8px;
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid var(--color-border);
}
</style>
