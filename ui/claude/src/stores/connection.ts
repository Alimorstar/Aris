import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import * as api from '@/utils/api'

export const useConnectionStore = defineStore('connection', () => {
  const connected = ref(false)
  const connecting = ref(false)
  const error = ref<string | null>(null)
  const backendInfo = ref<{ app: string; version: string; schema: number } | null>(null)

  const isReady = computed(() => connected.value && !connecting.value)

  async function connect() {
    if (connecting.value) return
    connecting.value = true
    error.value = null

    try {
      await api.connect()
      const info = await api.ping()
      backendInfo.value = info
      connected.value = true
    } catch (err) {
      error.value = err instanceof Error ? err.message : String(err)
      connected.value = false
    } finally {
      connecting.value = false
    }
  }

  async function disconnect() {
    try {
      await api.disconnect()
    } finally {
      connected.value = false
      backendInfo.value = null
    }
  }

  return {
    connected,
    connecting,
    error,
    backendInfo,
    isReady,
    connect,
    disconnect,
  }
})
