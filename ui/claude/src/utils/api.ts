import { invoke } from '@tauri-apps/api/core'
import type {
  Chain,
  ChainSummary,
  RunResult,
  StatusInfo,
  LogEntry,
  HistoryEntry,
} from '@/types'

/** 连接后端 */
export async function connect(): Promise<void> {
  await invoke('connect')
}

/** 断开连接 */
export async function disconnect(): Promise<void> {
  await invoke('disconnect')
}

/** 通用 IPC 命令 */
async function ipcCommand<T = unknown>(cmd: string, args: Record<string, unknown> = {}): Promise<T> {
  return await invoke<T>('ipc_command', { cmd, args })
}

// ============ 读命令 ============

export async function ping() {
  return await ipcCommand<{ app: string; version: string; proto: number; schema: number; pid: number }>('ping')
}

export async function listChains(kind?: 'normal' | 'temp'): Promise<ChainSummary[]> {
  return await ipcCommand<ChainSummary[]>('list_chains', kind ? { kind } : {})
}

export async function getChain(key: string): Promise<Chain & { running?: boolean }> {
  return await ipcCommand<Chain & { running?: boolean }>('get_chain', { key })
}

export async function runChain(
  key: string,
  options?: { task?: string; node?: string; trigger?: string }
): Promise<RunResult> {
  return await ipcCommand<RunResult>('run_chain', { key, ...options })
}

export async function stopChain(key: string): Promise<{ stopped: boolean }> {
  return await ipcCommand('stop_chain', { key })
}

export async function getStatus(key?: string): Promise<StatusInfo> {
  return await ipcCommand('get_status', key ? { key } : {})
}

export async function tailLog(options?: {
  n?: number
  chain?: string
  task?: string
  node?: string
  level?: string
}): Promise<LogEntry[]> {
  return await ipcCommand('tail_log', options || {})
}

export async function getHistory(key?: string, limit?: number): Promise<HistoryEntry[]> {
  return await ipcCommand('get_history', { key, limit })
}

export async function reload(): Promise<{ reloaded: boolean; chain_count: number }> {
  return await ipcCommand('reload')
}

export async function shutdown(): Promise<{ ok: boolean }> {
  return await ipcCommand('shutdown')
}

// ============ 写命令 ============

export interface ValidationResult {
  ok: boolean
  errors: string[]
  warnings: string[]
}

export interface ChainWriteResult {
  chain: Chain
  validation: ValidationResult
  running?: boolean
}

export async function createChain(chain: Chain): Promise<ChainWriteResult> {
  return await ipcCommand('create_chain', { chain })
}

export async function updateChain(
  chain: Chain,
  expectedRev?: number,
  expectedUpdatedAt?: string
): Promise<ChainWriteResult> {
  const args: Record<string, unknown> = { chain }
  if (expectedRev !== undefined) args.expected_rev = expectedRev
  if (expectedUpdatedAt) args.expected_updated_at = expectedUpdatedAt
  return await ipcCommand('update_chain', args)
}

export async function deleteChain(key: string): Promise<{ deleted: boolean; chain_id: string; running: boolean }> {
  return await ipcCommand('delete_chain', { key })
}

export async function validateChain(chain: Chain): Promise<ValidationResult> {
  return await ipcCommand('validate_chain', { chain })
}

export async function checkCode(
  code: string,
  kind?: 'node' | 'chain' | 'task',
  label?: string
): Promise<{ ok: boolean; error?: string }> {
  return await ipcCommand('check_code', { code, kind, label })
}
