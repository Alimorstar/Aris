import { defineStore } from 'pinia'
import { ref } from 'vue'
import * as api from '@/utils/api'
import type { LogEntry } from '@/types'

export const useLogsStore = defineStore('logs', () => {
  const logs = ref<LogEntry[]>([])
  const loading = ref(false)

  async function fetchLogs(options?: {
    n?: number
    chain?: string
    task?: string
    node?: string
    level?: string
  }) {
    loading.value = true
    try {
      logs.value = await api.tailLog(options)
    } finally {
      loading.value = false
    }
  }

  function clearLogs() {
    logs.value = []
  }

  return {
    logs,
    loading,
    fetchLogs,
    clearLogs,
  }
})
