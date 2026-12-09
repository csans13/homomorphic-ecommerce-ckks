import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import * as client from '@/api/client'
import * as server from '@/api/server'
import type {
  CatalogDiscount,
  CatalogProduct,
  Exchange,
  KeySlot,
  ProfileName,
  PublicKeyBundle,
} from '@/api/types'

const USER_KEY = 'ckks.user_id'
const expectedKey = (userId: string): string => `ckks.expected.${userId}`

export interface BalanceView {
  ct: string
  raw: number
  rounded: number
  version: number | null
  updatedAt: string | null
}

export interface HistoryEntry {
  txId: string
  seq: number | null
  createdAt: string | null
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
  const userId = ref(localStorage.getItem(USER_KEY) ?? '')
  const keys = ref<PublicKeyBundle | null>(null)
  // Konteks rahasia yang disimpan client service, satu per user id
  const keySlots = ref<KeySlot[]>([])
  const serverReady = ref(false)
  const balance = ref<BalanceView | null>(null)
  const catalog = ref<CatalogProduct[]>([])
  const history = ref<HistoryEntry[]>([])
  const lastExchange = ref<Exchange | null>(null)
  const lastEvalMs = ref<Record<string, number> | null>(null)
  // Plaintext ledger disimpan di browser, hanya utk ukur error CKKS
  const expectedBalance = ref<number | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)
  const status = ref<string | null>(null)

  const isActivated = computed(() => userId.value !== '' && keys.value !== null)
  const hasLocalKeys = computed(() =>
    keySlots.value.some((slot) => slot.user_id === userId.value),
  )
  const accuracyDelta = computed(() => {
    if (!balance.value || expectedBalance.value === null) return null
    return balance.value.rounded - expectedBalance.value
  })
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
    const next = id.trim()
    if (next !== userId.value) {
      // Ciphertext dan nilai hasil dekripsi hanya milik satu akun
      balance.value = null
      history.value = []
      keys.value = null
    }
    userId.value = next
    localStorage.setItem(USER_KEY, userId.value)
    const stored = localStorage.getItem(expectedKey(userId.value))
    expectedBalance.value = stored === null ? null : Number(stored)
  }

  function setExpected(value: number): void {
    expectedBalance.value = round2(value)
    localStorage.setItem(expectedKey(userId.value), String(expectedBalance.value))
  }

  function record(label: string, request: unknown, response: unknown): void {
    lastExchange.value = { label, request, response }
  }

  function applyBundle(bundle: PublicKeyBundle): void {
    keys.value = bundle
  }

  async function refreshKeySlots(): Promise<void> {
    try {
      keySlots.value = await client.listKeySlots()
    } catch (cause) {
      error.value = failureMessage(cause)
    }
  }

  async function applyBalance(
    ct: string,
    meta: { version?: number; updated_at?: string } = {},
  ): Promise<void> {
    const raw = first(await client.decrypt(ct, 1, userId.value))
    balance.value = {
      ct,
      raw: raw === 0 ? 0 : raw,
      rounded: round2(raw),
      version: meta.version ?? null,
      updatedAt: meta.updated_at ?? null,
    }
  }

  function failureMessage(cause: unknown): string {
    const text = message(cause)
    if (text.startsWith('409')) {
      return 'User ini sudah ada di server. Aktivasi ulang akan mengganti key dan mengembalikan saldo ke nol.'
    }
    return text
  }

  async function activate(id: string, profile: ProfileName): Promise<void> {
    loading.value = true
    error.value = null
    status.value = `Menyiapkan key profil ${profile} di client service.`
    try {
      setUserId(id)
      const bundle = await client.generateKeys(profile, userId.value, (stage) => {
        const stageLabels: Record<string, string> = {
          starting: 'menyiapkan worker',
          generating_keys: 'membuat key kriptografi (dapat memerlukan beberapa menit)',
          saving_secret_context: 'menyimpan konteks rahasia secara lokal',
          serializing_public_context: 'menyiapkan public context',
          completed: 'selesai',
          failed: 'gagal',
        }
        status.value = `Pembuatan key profil ${profile}: ${stageLabels[stage] ?? stage}.`
      })
      applyBundle(bundle)
      await refreshKeySlots()
      const zeroCt = await client.encrypt([0], userId.value)
      const request = {
        user_id: userId.value,
        profile: bundle.profile,
        poly_modulus_degree: bundle.poly_modulus_degree,
        coeff_mod_bit_sizes: bundle.coeff_mod_bit_sizes,
        global_scale: bundle.global_scale,
        public_context_b64: bundle.public_context_b64,
        balance_ct: zeroCt,
      }
      const response = await server.activate(request)
      record('POST /activate', request, response)
      serverReady.value = response !== null
      if (!response) {
        status.value = 'Key sudah dibuat, tetapi endpoint aktivasi server tidak mengembalikan data.'
      } else {
        status.value = `Akun ${response.user_id} ${response.status ?? 'aktif'} (profil ${response.profile ?? bundle.profile}).`
      }
      setExpected(0)
      await applyBalance(response?.balance_ct ?? zeroCt)
    } catch (cause) {
      error.value = failureMessage(cause)
    } finally {
      loading.value = false
    }
  }

  // Pakai ulang keys yang sudah tersimpan di client service untuk user ini
  async function loadExistingAccount(): Promise<void> {
    if (!userId.value) {
      error.value = 'Isi User ID terlebih dahulu.'
      return
    }
    loading.value = true
    error.value = null
    status.value = null
    try {
      await refreshKeySlots()
      if (!hasLocalKeys.value) {
        error.value =
          `Tidak ada key tersimpan untuk "${userId.value}" di client service ini. ` +
          'Aktivasi akun dulu, atau import secret bundle hasil export.'
        return
      }
      const bundle = await client.getPublicKeys(userId.value)
      applyBundle(bundle)
      await refreshBalance()
      status.value = `Key tersimpan untuk ${userId.value} dimuat (profil ${bundle.profile}).`
    } catch (cause) {
      error.value = failureMessage(cause)
    } finally {
      loading.value = false
    }
  }

  // Downlaod konteks secret user aktif untuk backup (bukti U02)
  async function exportSecretBundle(): Promise<void> {
    error.value = null
    try {
      const bundle = await client.exportKeys(userId.value)
      const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `${userId.value || 'client'}-secret-bundle.json`
      link.click()
      URL.revokeObjectURL(url)
      status.value = `Secret bundle untuk ${userId.value} berhasil diexport. Simpan dengan aman.`
    } catch (cause) {
      error.value = failureMessage(cause)
    }
  }

  // Restore bundle rahasia hasil export ke slot user aktif
  async function importSecretBundle(secretContextB64: string): Promise<void> {
    loading.value = true
    error.value = null
    status.value = null
    try {
      const bundle = await client.importKeys(secretContextB64, userId.value)
      applyBundle(bundle)
      await refreshKeySlots()
      await refreshBalance()
      status.value = `Secret bundle untuk ${userId.value} berhasil diimport (profil ${bundle.profile}).`
    } catch (cause) {
      error.value = failureMessage(cause)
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
        await applyBalance(response.balance_ct, response)
      } else {
        error.value = 'Server tidak mengembalikan balance.'
      }
    } catch (cause) {
      error.value = failureMessage(cause)
    } finally {
      loading.value = false
    }
  }

  async function topup(amount: number): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const amountCt = await client.encrypt([amount], userId.value)
      const request = { user_id: userId.value, amount_ct: amountCt }
      const response = await server.topup(request)
      record('POST /topup', request, response)
      if (!response) throw new Error('Endpoint topup tidak mengembalikan ciphertext.')
      serverReady.value = true
      lastEvalMs.value = response.eval_timing_ms ?? null
      await applyBalance(response.balance_ct, response)
      if (expectedBalance.value !== null) setExpected(expectedBalance.value + amount)
      status.value = `Topup sebesar ${amount.toFixed(2)} berhasil.`
    } catch (cause) {
      error.value = failureMessage(cause)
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
      const quantityCt = await client.encrypt([quantity], userId.value)
      const metaCt = await client.encrypt(
        [product.numeric_id, quantity, discount ? discount.numeric_id : 0],
        userId.value,
      )
      const request = {
        user_id: userId.value,
        product_id: product.product_id,
        discount_code: discount?.code ?? null,
        quantity_ct: quantityCt,
        meta_ct: metaCt,
      }
      const response = await server.transact(request)
      record('POST /transact', request, response)
      if (!response) throw new Error('Endpoint transact tidak mengembalikan ciphertext.')
      serverReady.value = true
      lastEvalMs.value = response.eval_timing_ms ?? null
      const totalRaw = first(await client.decrypt(response.total_ct, 1, userId.value))
      await applyBalance(response.balance_ct)
      const reference =
        product.unit_price * quantity * (1 - (discount?.percent ?? 0)) -
        (discount?.amount ?? 0)
      if (expectedBalance.value !== null) setExpected(expectedBalance.value - reference)
      status.value = `Transaksi ${response.tx_id} tercatat.`
      return totalRaw
    } catch (cause) {
      error.value = failureMessage(cause)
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
      error.value = failureMessage(cause)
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
        const meta = await client.decrypt(item.meta_ct, 3, userId.value)
        const product = catalogByNumericId.value.get(Math.round(meta[0] ?? 0))
        const discount = discountByNumericId.value.get(Math.round(meta[2] ?? 0))
        const totalRaw = first(await client.decrypt(item.total_ct, 1, userId.value))
        entries.push({
          txId: item.tx_id,
          seq: item.user_seq ?? null,
          createdAt: item.created_at ?? null,
          productName: product?.name ?? 'produk tidak dikenal',
          quantity: round2(meta[1] ?? 0),
          discountCode: discount?.code ?? null,
          totalRaw,
          metaCt: item.meta_ct,
          totalCt: item.total_ct,
        })
      }
      history.value = entries
      if (items.length === 0) status.value = 'Belum ada transaksi.'
    } catch (cause) {
      error.value = failureMessage(cause)
    } finally {
      loading.value = false
    }
  }

  return {
    userId,
    keys,
    keySlots,
    serverReady,
    balance,
    catalog,
    history,
    lastExchange,
    lastEvalMs,
    expectedBalance,
    accuracyDelta,
    loading,
    error,
    status,
    isActivated,
    hasLocalKeys,
    setUserId,
    activate,
    loadExistingAccount,
    exportSecretBundle,
    importSecretBundle,
    refreshBalance,
    topup,
    transact,
    loadCatalog,
    loadHistory,
    refreshKeySlots,
  }
})
