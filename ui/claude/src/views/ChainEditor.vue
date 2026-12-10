<template>
  <div class="editor-view">
    <!-- 顶部工具栏 -->
    <div class="editor-toolbar">
      <div class="toolbar-left">
        <el-button text :icon="'ArrowLeft'" @click="goBack">返回</el-button>
        <el-divider direction="vertical" />
        <span class="chain-name-display">
          {{ isNew ? '新建任务链' : (chain?.name || '加载中...') }}
        </span>
        <el-tag v-if="isDirty" type="warning" size="small">未保存</el-tag>
        <el-tag v-if="isReadOnly" type="info" size="small">只读</el-tag>
      </div>
      <div class="toolbar-right">
        <el-button v-if="!isNew && !isReadOnly" size="small" @click="validateNow">
          <SvgIcon name="check" :size="14" />
          校验
        </el-button>
        <el-button
          v-if="!isReadOnly"
          size="small"
          type="primary"
          :loading="saving"
          @click="save"
        >
          <SvgIcon name="save" :size="14" />
          保存
        </el-button>
        <el-button
          v-if="!isNew && !chain?.running"
          size="small"
          type="success"
          @click="runChain"
        >
          <SvgIcon name="play" :size="14" />
          运行
        </el-button>
        <el-button
          v-if="chain?.running"
          size="small"
          type="danger"
          @click="stopChain"
        >
          <SvgIcon name="stop" :size="14" />
          停止
        </el-button>
      </div>
    </div>

    <!-- 校验结果条 -->
    <div v-if="validationResult && (!validationResult.ok || validationResult.warnings.length > 0)" class="validation-bar">
      <div v-for="err in validationResult.errors" :key="err" class="val-item error">
        <SvgIcon name="warning" :size="14" />
        {{ err }}
      </div>
      <div v-for="warn in validationResult.warnings" :key="warn" class="val-item warning">
        <SvgIcon name="info" :size="14" />
        {{ warn }}
      </div>
    </div>

    <!-- 冲突提示 -->
    <el-alert
      v-if="conflictInfo"
      type="warning"
      :title="conflictInfo"
      show-icon
      closable
      style="margin: 0 24px 16px"
      @close="conflictInfo = null"
    />

    <div v-if="loading" class="editor-loading">
      <el-icon class="is-loading"><Loading /></el-icon>
      加载中...
    </div>

    <div v-else class="editor-body">
      <!-- 左侧：基本信息 + 任务列表 -->
      <div class="editor-left">
        <!-- 基本信息 -->
        <el-card class="info-card">
          <template #header>基本信息</template>

          <el-form :model="form" label-position="top" :disabled="isReadOnly">
            <el-form-item label="名称" required>
              <el-input v-model="form.name" @input="markDirty" />
            </el-form-item>

            <el-form-item label="描述">
              <el-input v-model="form.description" type="textarea" :rows="2" @input="markDirty" />
            </el-form-item>

            <el-form-item label="调度模式">
              <el-select v-model="form.scheduleMode" @change="markDirty">
                <el-option value="manual" label="手动触发" />
                <el-option value="once" label="单次运行" />
                <el-option value="daily" label="每日运行" />
                <el-option value="interval" label="间隔运行" />
              </el-select>
            </el-form-item>

            <el-form-item label="启用">
              <el-switch v-model="form.enabled" @change="markDirty" />
            </el-form-item>
          </el-form>
        </el-card>

        <!-- 任务列表 -->
        <el-card class="tasks-card">
          <template #header>
            <div style="display: flex; justify-content: space-between; align-items: center">
              <span>任务</span>
              <el-button v-if="!isReadOnly" size="small" type="primary" @click="addTask">
                <SvgIcon name="add" :size="14" />
                添加任务
              </el-button>
            </div>
          </template>

          <div v-if="form.tasks.length === 0" class="tasks-empty">
            <p>还没有任务</p>
            <el-button v-if="!isReadOnly" @click="addTask">添加第一个任务</el-button>
          </div>

          <div v-else class="tasks-list">
            <div
              v-for="task in form.tasks"
              :key="task.id"
              class="task-item"
              :class="{ active: selectedTask?.id === task.id }"
              @click="selectTask(task)"
            >
              <SvgIcon name="node" :size="16" color="var(--color-brand)" />
              <span class="task-name">{{ task.name || '未命名任务' }}</span>
              <span class="task-node-count">{{ task.nodes.length }} 节点</span>
            </div>
          </div>
        </el-card>
      </div>

      <!-- 右侧：节点编辑区 -->
      <div class="editor-right">
        <div v-if="!selectedTask" class="editor-placeholder">
          <SvgIcon name="node" :size="80" color="var(--color-text-tertiary)" />
          <p>从左侧选择一个任务开始编辑</p>
        </div>

        <div v-else class="nodes-editor">
          <div class="nodes-toolbar">
            <el-input
              v-model="selectedTask.name"
              placeholder="任务名称"
              size="small"
              style="width: 200px"
              :disabled="isReadOnly"
              @input="markDirty"
            />
            <el-button
              v-if="!isReadOnly"
              size="small"
              type="primary"
              @click="addNode"
            >
              <SvgIcon name="add" :size="14" />
              添加节点
            </el-button>
            <el-button
              v-if="!isReadOnly"
              size="small"
              type="danger"
              @click="deleteTask"
            >
              删除任务
            </el-button>
          </div>

          <el-collapse v-model="expandedNodes" class="nodes-collapse">
            <el-collapse-item
              v-for="node in selectedTask.nodes"
              :key="node.id"
              :name="node.id"
            >
              <template #title>
                <div class="node-title">
                  <SvgIcon name="node" :size="14" />
                  <span>{{ node.name || '未命名节点' }}</span>
                  <el-tag v-if="node.exposed" size="small">已暴露</el-tag>
                </div>
              </template>

              <div class="node-editor">
                <div class="node-meta">
                  <el-input
                    v-model="node.name"
                    placeholder="节点名称"
                    size="small"
                    :disabled="isReadOnly"
                    @input="markDirty"
                  />
                  <el-switch
                    v-model="node.exposed"
                    active-text="暴露"
                    :disabled="isReadOnly"
                    @change="markDirty"
                  />
                </div>

                <div class="code-editor-wrap">
                  <CodeEditor
                    :value="node.code || ''"
                    :readonly="isReadOnly"
                    @change="updateNodeCode(node, $event)"
                  />
                </div>

                <div v-if="!isReadOnly" class="node-footer">
                  <el-button size="small" type="danger" @click="deleteNode(node.id)">
                    删除节点
                  </el-button>
                </div>
              </div>
            </el-collapse-item>
          </el-collapse>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import * as api from '@/utils/api'
import type { Chain, ChainNode, ChainTask, ValidationResult } from '@/types'
import SvgIcon from '@/components/common/SvgIcon.vue'
import CodeEditor from '@/components/editor/CodeEditor.vue'

const route = useRoute()
const router = useRouter()

const loading = ref(false)
const saving = ref(false)
const dirty = ref(false)
const conflictInfo = ref<string | null>(null)
const validationResult = ref<ValidationResult | null>(null)

const chain = ref<Chain | null>(null)
const selectedTask = ref<ChainTask | null>(null)
const expandedNodes = ref<string[]>([])

interface EditorForm {
  name: string
  description: string
  scheduleMode: string
  enabled: boolean
  tasks: ChainTask[]
}

const form = ref<EditorForm>({
  name: '',
  description: '',
  scheduleMode: 'manual',
  enabled: true,
  tasks: [],
})

const chainId = computed(() => route.params.id as string)
const isNew = computed(() => chainId.value === 'new' || !chainId.value)
const isDirty = computed(() => dirty.value)

// 只读模式：后端 ipc.allow_write=false 时（此处简化：保存失败会提示）
const isReadOnly = ref(false)

function markDirty() {
  dirty.value = true
}

function goBack() {
  if (dirty.value) {
    ElMessageBox.confirm('有未保存的修改，确定离开吗？', '未保存', { type: 'warning' })
      .then(() => router.push('/chains'))
      .catch(() => {})
  } else {
    router.push('/chains')
  }
}

let idCounter = 1000
function genId(prefix: string) {
  idCounter += 1
  return `${prefix}_${Date.now().toString(36)}${idCounter}`
}

function addTask() {
  const task: ChainTask = {
    id: '',
    name: '新任务',
    nodes: [],
  }
  form.value.tasks.push(task)
  selectedTask.value = task
  markDirty()
}

function selectTask(task: ChainTask) {
  selectedTask.value = task
}

function deleteTask() {
  if (!selectedTask.value) return
  const idx = form.value.tasks.findIndex(t => t.id === selectedTask.value!.id)
  if (idx >= 0) {
    form.value.tasks.splice(idx, 1)
    selectedTask.value = form.value.tasks[idx - 1] || null
    markDirty()
  }
}

function addNode() {
  if (!selectedTask.value) return
  const node: ChainNode = {
    id: '',
    name: '新节点',
    exposed: false,
    code: 'log("hello")\n',
    jumps: null,
  }
  selectedTask.value.nodes.push(node)
  expandedNodes.value.push(node.id || node.name)
  markDirty()
}

function deleteNode(nodeId: string) {
  if (!selectedTask.value) return
  const idx = selectedTask.value.nodes.findIndex(n => n.id === nodeId)
  if (idx >= 0) {
    selectedTask.value.nodes.splice(idx, 1)
    markDirty()
  }
}

function updateNodeCode(node: ChainNode, code: string) {
  node.code = code
  markDirty()
}

async function validateNow() {
  validationResult.value = await api.validateChain(buildChain())
  if (validationResult.value.ok && validationResult.value.warnings.length === 0) {
    ElMessage.success('校验通过')
  }
}

function buildChain(): Chain {
  const tasks = form.value.tasks.map(t => ({
    ...t,
    nodes: t.nodes.map(n => ({ ...n })),
  }))
  const result: Record<string, unknown> = {
    id: isNew.value ? '' : chain.value?.id,
    name: form.value.name,
    kind: chain.value?.kind || 'normal',
    enabled: form.value.enabled,
    description: form.value.description,
    schedule: { mode: form.value.scheduleMode },
    tasks,
  }
  // 保留 _extra
  if (chain.value?._extra) {
    result._extra = chain.value._extra
  }
  return result as unknown as Chain
}

async function save() {
  if (saving.value) return
  if (!form.value.name.trim()) {
    ElMessage.warning('请填写任务链名称')
    return
  }
  saving.value = true
  try {
    const chainData = buildChain()
    const result = isNew.value
      ? await api.createChain(chainData)
      : await api.updateChain(chainData, chain.value?.rev, chain.value?.updated_at)

    if (result.validation && !result.validation.ok) {
      validationResult.value = result.validation
      ElMessage.warning('保存成功，但校验发现问题')
    } else {
      ElMessage.success('保存成功')
    }
    dirty.value = false
    if (isNew.value && result.chain?.id) {
      router.replace(`/chains/${result.chain.id}`)
    } else if (result.chain) {
      chain.value = result.chain
    }
  } catch (err) {
    handleSaveError(err)
  } finally {
    saving.value = false
  }
}

function handleSaveError(err: unknown) {
  const msg = err instanceof Error ? err.message : String(err)
  if (msg.includes('conflict') || msg.includes('rev') || msg.includes('updated_at')) {
    conflictInfo.value = '保存冲突：这条任务链已被其他程序修改。请刷新后重试。'
  } else if (msg.includes('read-only') || msg.includes('allow_write')) {
    isReadOnly.value = true
    ElMessage.error('后端处于只读模式（ipc.allow_write=false），无法保存')
  } else {
    ElMessage.error('保存失败: ' + msg)
  }
}

async function runChain() {
  if (!chain.value?.id) return
  try {
    await api.runChain(chain.value.id)
    ElMessage.success('已触发运行')
  } catch (err) {
    ElMessage.error('运行失败: ' + err)
  }
}

async function stopChain() {
  if (!chain.value?.id) return
  try {
    await api.stopChain(chain.value.id)
    ElMessage.success('已请求停止（停止是异步操作，稍后刷新状态）')
  } catch (err) {
    ElMessage.error('停止失败: ' + err)
  }
}

async function load() {
  if (isNew.value) {
    form.value = {
      name: '',
      description: '',
      scheduleMode: 'manual',
      enabled: true,
      tasks: [],
    }
    return
  }
  loading.value = true
  try {
    const data = await api.getChain(chainId.value)
    chain.value = data
    form.value = {
      name: data.name || '',
      description: (data.description as string) || '',
      scheduleMode: data.schedule?.mode || 'manual',
      enabled: data.enabled !== false,
      tasks: (data.tasks || []).map(t => ({ ...t, nodes: (t.nodes || []).map(n => ({ ...n })) })),
    }
    if (form.value.tasks.length > 0) {
      selectedTask.value = form.value.tasks[0]
    }
  } catch (err) {
    ElMessage.error('加载失败: ' + err)
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  load()
})
</script>

<style scoped>
.editor-view {
  display: flex;
  flex-direction: column;
  height: 100vh;
  overflow: hidden;
}

.editor-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 20px;
  background: var(--color-bg-secondary);
  border-bottom: 1px solid var(--color-border);
  flex-shrink: 0;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.toolbar-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.chain-name-display {
  font-size: 16px;
  font-weight: 600;
  color: var(--color-text-primary);
}

.validation-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding: 8px 20px;
  background: var(--color-bg-tertiary);
  border-bottom: 1px solid var(--color-border);
  flex-shrink: 0;
}

.val-item {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  padding: 4px 8px;
  border-radius: var(--radius-sm);
}

.val-item.error {
  background: rgba(245, 108, 108, 0.1);
  color: var(--color-danger);
}

.val-item.warning {
  background: rgba(230, 162, 60, 0.1);
  color: var(--color-warning);
}

.editor-loading {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  flex: 1;
  color: var(--color-text-secondary);
}

.editor-body {
  flex: 1;
  display: flex;
  overflow: hidden;
}

.editor-left {
  width: 300px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 16px;
  overflow-y: auto;
  border-right: 1px solid var(--color-border);
}

.info-card,
.tasks-card {
  flex-shrink: 0;
}

.tasks-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 24px;
  color: var(--color-text-secondary);
}

.tasks-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.task-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: background var(--transition-fast);
}

.task-item:hover {
  background: var(--color-bg-tertiary);
}

.task-item.active {
  background: rgba(64, 158, 255, 0.15);
}

.task-name {
  flex: 1;
  font-size: 14px;
  color: var(--color-text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.task-node-count {
  font-size: 12px;
  color: var(--color-text-tertiary);
}

.editor-right {
  flex: 1;
  overflow-y: auto;
  padding: 16px;
}

.editor-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  gap: 16px;
  color: var(--color-text-secondary);
}

.nodes-editor {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.nodes-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
}

.nodes-collapse {
  flex: 1;
}

.node-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
}

.node-editor {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 8px 0;
}

.node-meta {
  display: flex;
  align-items: center;
  gap: 12px;
}

.code-editor-wrap {
  border-radius: var(--radius-sm);
  overflow: hidden;
  border: 1px solid var(--color-border);
  min-height: 200px;
}

.node-footer {
  display: flex;
  justify-content: flex-end;
}
</style>
