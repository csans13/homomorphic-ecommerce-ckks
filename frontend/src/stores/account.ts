import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import * as client from '@/api/client'
import * as server from '@/api/server'
import type {
  CatalogDiscount,
  CatalogProduct,
  Exchange,
  ProfileName,
  PublicKeyBundle,
} from '@/api/types'

const STORAGE_KEY = 'ckks.user_id'

export interface BalanceView {
  ct: string
  raw: number
  rounded: number
}

export interface HistoryEntry {
  txId: string
  productName: string
  quantity: number
  discountCode: string | null
  totalRaw: number
  metaCt: string
  totalCt: string
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

function first(values: number[]): number {
  return values[0] ?? Number.NaN
}

function round2(value: number): number {
  return Math.round(value * 100) / 100
}

export const useAccountStore = defineStore('account', () => {
  const userId = ref(localStorage.getItem(STORAGE_KEY) ?? '')
  const keys = ref<PublicKeyBundle | null>(null)
  const serverReady = ref(false)
  const balance = ref<BalanceView | null>(null)
  const catalog = ref<CatalogProduct[]>([])
  const history = ref<HistoryEntry[]>([])
  const lastExchange = ref<Exchange | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)
  const status = ref<string | null>(null)

  const isActivated = computed(() => userId.value !== '' && keys.value !== null)
  const catalogByNumericId = computed(
    () => new Map(catalog.value.map((item) => [item.numeric_id, item])),
  )
  const discountByNumericId = computed(() => {
    const map = new Map<number, CatalogDiscount>()
    for (const product of catalog.value) {
      for (const discount of product.discount_codes) map.set(discount.numeric_id, discount)
    }
    return map
  })

  function setUserId(id: string): void {
    userId.value = id.trim()
    localStorage.setItem(STORAGE_KEY, userId.value)
  }

  function record(label: string, request: unknown, response: unknown): void {
    lastExchange.value = { label, request, response }
  }

  async function applyBalance(ct: string): Promise<void> {
    const raw = first(await client.decrypt(ct, 1))
    balance.value = { ct, raw: raw === 0 ? 0 : raw, rounded: round2(raw) }
  }

  async function activate(id: string, profile: ProfileName): Promise<void> {
    loading.value = true
    error.value = null
    status.value = null
    try {
      setUserId(id)
      const bundle = await client.generateKeys(profile)
      keys.value = bundle
      const zeroCt = await client.encrypt([0])
      const request = {
        user_id: userId.value,
        profile: bundle.profile,
        poly_modulus_degree: bundle.poly_modulus_degree,
        coeff_mod_bit_sizes: bundle.coeff_mod_bit_sizes,
        global_scale: bundle.global_scale,
        public_context_b64: bundle.public_context_b64,
        balance_ct: zeroCt,
      }
      let balanceCt = zeroCt
      try {
        const response = await server.activate(request)
        record('POST /activate', request, response)
        serverReady.value = response !== null
        if (response) {
          balanceCt = response.balance_ct
        } else {
          status.value = 'Keys generated, but the server activation endpoint is not implemented yet.'
        }
      } catch (cause) {
        serverReady.value = false
        record('POST /activate (failed)', request, message(cause))
        status.value = `Keys generated locally. Server activation failed: ${message(cause)}`
      }
      await applyBalance(balanceCt)
    } catch (cause) {
      error.value = message(cause)
    } finally {
      loading.value = false
    }
  }

  async function refreshBalance(): Promise<void> {
    if (!userId.value) return
    loading.value = true
    error.value = null
    try {
      const response = await server.getBalance(userId.value)
      record(`GET /balance/${userId.value}`, null, response)
      if (response) {
        serverReady.value = true
        await applyBalance(response.balance_ct)
      } else if (balance.value) {
        status.value = 'Server returned no balance (endpoint not implemented); showing the last local value.'
      } else {
        error.value = 'Server returned no balance.'
      }
    } catch (cause) {
      error.value = message(cause)
    } finally {
      loading.value = false
    }
  }

  async function topup(amount: number): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const amountCt = await client.encrypt([amount])
      const request = { user_id: userId.value, amount_ct: amountCt }
      const response = await server.topup(request)
      record('POST /topup', request, response)
      if (!response) {
        throw new Error('Topup endpoint returned no ciphertext (server not implemented yet).')
      }
      serverReady.value = true
      await applyBalance(response.balance_ct)
      status.value = `Topup of ${amount.toFixed(2)} applied.`
    } catch (cause) {
      error.value = message(cause)
    } finally {
      loading.value = false
    }
  }

  async function transact(
    product: CatalogProduct,
    discount: CatalogDiscount | null,
    quantity: number,
  ): Promise<number | null> {
    loading.value = true
    error.value = null
    try {
      const quantityCt = await client.encrypt([quantity])
      const metaCt = await client.encrypt([
        product.numeric_id,
        quantity,
        discount ? discount.numeric_id : 0,
      ])
      const request = {
        user_id: userId.value,
        product_id: product.product_id,
        discount_code: discount?.code ?? null,
        quantity_ct: quantityCt,
        meta_ct: metaCt,
      }
      const response = await server.transact(request)
      record('POST /transact', request, response)
      if (!response) {
        throw new Error('Transact endpoint returned no ciphertext (server not implemented yet).')
      }
      serverReady.value = true
      const totalRaw = first(await client.decrypt(response.total_ct, 1))
      await applyBalance(response.balance_ct)
      status.value = `Transaction ${response.tx_id} recorded.`
      return totalRaw
    } catch (cause) {
      error.value = message(cause)
      return null
    } finally {
      loading.value = false
    }
  }

  async function loadCatalog(): Promise<void> {
    if (catalog.value.length > 0) return
    try {
      catalog.value = await server.getCatalog()
    } catch (cause) {
      error.value = message(cause)
    }
  }

  async function loadHistory(): Promise<void> {
    if (!userId.value) return
    loading.value = true
    error.value = null
    try {
      await loadCatalog()
      const items = await server.getTransactions(userId.value)
      record(`GET /transactions/${userId.value}`, null, items)
      const entries: HistoryEntry[] = []
      for (const item of items) {
        const meta = await client.decrypt(item.meta_ct, 3)
        const product = catalogByNumericId.value.get(Math.round(meta[0] ?? 0))
        const discount = discountByNumericId.value.get(Math.round(meta[2] ?? 0))
        const totalRaw = first(await client.decrypt(item.total_ct, 1))
        entries.push({
          txId: item.tx_id,
          productName: product?.name ?? 'unknown product',
          quantity: Math.round((meta[1] ?? 0) * 100) / 100,
          discountCode: discount?.code ?? null,
          totalRaw,
          metaCt: item.meta_ct,
          totalCt: item.total_ct,
        })
      }
      history.value = entries
      if (items.length === 0) status.value = 'No transactions yet (or the endpoint is not implemented).'
    } catch (cause) {
      error.value = message(cause)
    } finally {
      loading.value = false
    }
  }

  return {
    userId,
    keys,
    serverReady,
    balance,
    catalog,
    history,
    lastExchange,
    loading,
    error,
    status,
    isActivated,
    setUserId,
    activate,
    refreshBalance,
    topup,
    transact,
    loadCatalog,
    loadHistory,
  }
})
