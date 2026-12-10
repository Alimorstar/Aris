import { defineStore } from 'pinia'
import { ref } from 'vue'
import * as api from '@/utils/api'
import type { StatusInfo } from '@/types'

export const useRuntimeStore = defineStore('runtime', () => {
  const status = ref<StatusInfo | null>(null)
  const loading = ref(false)

  async function fetchStatus(key?: string) {
    loading.value = true
    try {
      status.value = await api.getStatus(key)
    } finally {
      loading.value = false
    }
  }

  async function run(key: string, options?: { task?: string; node?: string; trigger?: string }) {
    return await api.runChain(key, options)
  }

  async function stop(key: string) {
    return await api.stopChain(key)
  }

  return {
    status,
    loading,
    fetchStatus,
    run,
    stop,
  }
})
