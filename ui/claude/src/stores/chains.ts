import { defineStore } from 'pinia'
import { ref } from 'vue'
import * as api from '@/utils/api'
import type { Chain, ChainSummary } from '@/types'

export const useChainsStore = defineStore('chains', () => {
  const chains = ref<ChainSummary[]>([])
  const loading = ref(false)
  const selectedChain = ref<Chain | null>(null)

  async function fetchChains(kind?: 'normal' | 'temp') {
    loading.value = true
    try {
      chains.value = await api.listChains(kind)
    } finally {
      loading.value = false
    }
  }

  async function fetchChain(key: string) {
    loading.value = true
    try {
      selectedChain.value = await api.getChain(key)
    } finally {
      loading.value = false
    }
  }

  async function saveChain(chain: Chain) {
    if (!chain.id || !chain.rev) {
      // 新建
      return await api.createChain(chain)
    } else {
      // 更新
      return await api.updateChain(chain, chain.rev, chain.updated_at)
    }
  }

  async function removeChain(key: string) {
    return await api.deleteChain(key)
  }

  async function validateChainData(chain: Chain) {
    return await api.validateChain(chain)
  }

  return {
    chains,
    loading,
    selectedChain,
    fetchChains,
    fetchChain,
    saveChain,
    removeChain,
    validateChainData,
  }
})
