/**
 * Aris2 IPC 协议类型定义
 * 对应 doc/19-本地接口协议.md v1.0
 */

// ============ 链结构 ============

export interface NodeJump {
  goto?: string | null
  exit?: boolean
  [key: string]: unknown
}

/** 任务链中的节点：一段 Python 代码 */
export interface ChainNode {
  id: string
  name: string
  exposed?: boolean
  code?: string
  jumps?: NodeJump[] | null
  [key: string]: unknown
}

/** 任务：节点的分组容器 */
export interface ChainTask {
  id: string
  name: string
  nodes: ChainNode[]
  [key: string]: unknown
}

/** 任务链 */
export interface Chain {
  id: string
  name: string
  kind: 'normal' | 'temp'
  enabled?: boolean
  description?: string
  schedule?: { mode: 'manual' | 'once' | 'daily' | 'interval'; [k: string]: unknown }
  tasks: ChainTask[]
  rev?: number
  created_at?: string
  updated_at?: string
  schema?: number
  _extra?: Record<string, unknown>
  running?: boolean
  [key: string]: unknown
}

// ============ 命令返回 ============

export interface ChainSummary {
  id: string
  name: string
  kind: 'normal' | 'temp'
  enabled: boolean
  next_run: string | null
  schedule: { mode: string; [k: string]: unknown } | null
  task_count: number
  node_count: number
  running: boolean
  updated_at?: string
}

export interface ChainDetail extends Chain {
  running?: boolean
}

export interface RunResult {
  chain_id: string
  chain_name: string
  run_id: string
  trigger: string
  started: boolean
}

export interface StatusInfo {
  running: { chain_id: string; chain_name: string; run_id: string; state: string }[]
  [key: string]: unknown
}

export interface LogEntry {
  ts: number
  level: 'info' | 'warn' | 'error' | 'debug'
  msg: string
  chain_id?: string | null
  task_id?: string | null
  node_id?: string | null
  run_id?: string | null
}

export interface HistoryEntry {
  run_id: string
  chain_id: string
  chain_name: string
  state: string
  started_at: string
  finished_at?: string | null
  [key: string]: unknown
}

// ============ 校验结果 ============

export interface ValidationResult {
  ok: boolean
  errors: string[]
  warnings: string[]
}

export interface CheckResult {
  node_name: string
  ok: boolean
  errors: string[]
}

// ============ 事件 ============

export type ArisEvent =
  | { event: 'chains_changed'; data: unknown }
  | { event: 'create'; data: { chain_id: string; rev?: number } }
  | { event: 'update'; data: { chain_id: string; rev?: number } }
  | { event: 'save'; data: { chain_id: string; rev?: number } }
  | { event: 'rescan'; data: { changed: string[] } }
  | { event: 'log'; data: LogEntry }
  | { event: 'status'; data: Record<string, unknown> }
  | { event: 'deleted'; data: { chain_id: string } }
  | { event: string; data: unknown }

// ============ 后端信息 ============

export interface BackendInfo {
  version: string
  ipc_version: number
  allow_write: boolean
  features?: string[]
}