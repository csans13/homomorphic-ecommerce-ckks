<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import CiphertextPreview from '@/components/CiphertextPreview.vue'
import { useAccountStore } from '@/stores/account'
import * as client from '@/api/client'
import * as server from '@/api/server'

const store = useAccountStore()
const leftValue = ref(1.5)
const rightValue = ref(1.5)
const resultCt = ref<string | null>(null)
const resultValue = ref<number | null>(null)
const referenceValue = ref<number | null>(null)
const resultInfo = ref<{ coeff_modulus_size: number; scale: number } | null>(null)
const evalTimingMs = ref<number | null>(null)
const operationCount = ref(0)
const loading = ref(false)
const error = ref('')
const status = ref('')

const absoluteError = computed(() => {
  if (
    resultValue.value === null ||
    referenceValue.value === null ||
    !Number.isFinite(referenceValue.value)
  ) {
    return null
  }
  return Math.abs(resultValue.value - referenceValue.value)
})

function message(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause)
}

function reset(): void {
  resultCt.value = null
  resultValue.value = null
  referenceValue.value = null
  resultInfo.value = null
  evalTimingMs.value = null
  operationCount.value = 0
  error.value = ''
  status.value = ''
}

async function evaluateCiphertexts(
  leftCt: string,
  rightCt: string,
  expectedProduct: number | null,
): Promise<void> {
  const response = await server.multiply({
    user_id: store.userId,
    left_ct: leftCt,
    right_ct: rightCt,
  })
  resultCt.value = response.result_ct
  resultInfo.value = response.result_info
  evalTimingMs.value = response.eval_timing_ms
  referenceValue.value = expectedProduct
  resultValue.value = null
  operationCount.value += 1

  const decrypted = await client.decrypt(response.result_ct, 1, store.userId)
  const value = decrypted[0]
  if (value === undefined || !Number.isFinite(value)) {
    throw new Error('Dekripsi hasil perkalian tidak menghasilkan angka yang valid.')
  }
  resultValue.value = value
  status.value = `Perkalian ke-${operationCount.value} berhasil.`
}

async function multiplyInputs(): Promise<void> {
  error.value = ''
  status.value = ''
  if (!store.userId) {
    error.value = 'Aktifkan atau muat akun terlebih dahulu.'
    return
  }
  if (!Number.isFinite(leftValue.value) || !Number.isFinite(rightValue.value)) {
    error.value = 'Kedua operand harus berupa angka yang valid.'
    return
  }

  loading.value = true
  reset()
  try {
    const [leftCt, rightCt] = await Promise.all([
      client.encrypt([leftValue.value], store.userId),
      client.encrypt([rightValue.value], store.userId),
    ])
    await evaluateCiphertexts(leftCt, rightCt, leftValue.value * rightValue.value)
  } catch (cause) {
    error.value = message(cause)
  } finally {
    loading.value = false
  }
}

async function squareResult(): Promise<void> {
  if (!resultCt.value) return
  error.value = ''
  status.value = ''
  loading.value = true
  try {
    const nextReference =
      referenceValue.value === null ? null : referenceValue.value * referenceValue.value
    await evaluateCiphertexts(resultCt.value, resultCt.value, nextReference)
  } catch (cause) {
    error.value = message(cause)
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <h1>Perkalian bebas</h1>
  <p class="muted">
    Operand dienkripsi di client lokal. Server mengalikan ciphertext tanpa menerima plaintext
    atau secret key. Hasil tidak mengubah saldo maupun riwayat transaksi.
  </p>

  <p v-if="!store.userId" class="card">
    Belum ada akun. <RouterLink to="/">Aktivasi atau muat akun dulu</RouterLink>.
  </p>

  <template v-else>
    <section class="card">
      <form class="row" @submit.prevent="multiplyInputs">
        <div class="field">
          <label for="multiply-left">Operand A</label>
          <input
            id="multiply-left"
            v-model.number="leftValue"
            type="number"
            step="any"
            required
          />
        </div>
        <div class="field">
          <label for="multiply-right">Operand B</label>
          <input
            id="multiply-right"
            v-model.number="rightValue"
            type="number"
            step="any"
            required
          />
        </div>
        <button type="submit" :disabled="loading">
          {{ loading ? 'Mengevaluasi…' : 'Enkripsi & kalikan' }}
        </button>
      </form>

      <div class="row" style="margin-top: 0.75rem">
        <button
          class="secondary"
          type="button"
          :disabled="loading || !resultCt"
          @click="squareResult"
        >
          Kuadratkan hasil
        </button>
        <button class="secondary" type="button" :disabled="loading || !resultCt" @click="reset">
          Reset eksperimen
        </button>
      </div>
      <p class="muted" style="margin-top: 0.5rem">
        Gunakan profil B untuk menguji kedalaman lebih besar. Setiap kuadrat mengonsumsi level
        modulus; saat level habis, server menolak operasi dan hasil terakhir yang valid tetap ada.
      </p>
      <p v-if="error" class="msg msg-error" role="alert">{{ error }}</p>
      <p v-if="status" class="msg" role="status">{{ status }}</p>
    </section>

    <section v-if="resultCt && resultInfo" class="card">
      <h2>Hasil evaluasi ciphertext</h2>
      <dl class="kv">
        <dt>hasil dekripsi</dt>
        <dd id="multiply-result">{{ resultValue === null ? '-' : resultValue.toFixed(6) }}</dd>
        <dt>acuan plaintext</dt>
        <dd>
          {{
            referenceValue === null || !Number.isFinite(referenceValue)
              ? '-'
              : referenceValue.toFixed(6)
          }}
        </dd>
        <dt>absolute error</dt>
        <dd>{{ absoluteError === null ? '-' : absoluteError.toExponential(3) }}</dd>
        <dt>coeff modulus size</dt>
        <dd id="multiply-level">{{ resultInfo.coeff_modulus_size }}</dd>
        <dt>scale</dt>
        <dd>{{ resultInfo.scale.toExponential(3) }}</dd>
        <dt>perkalian berhasil</dt>
        <dd id="multiply-count">{{ operationCount }}</dd>
        <dt>waktu evaluasi server</dt>
        <dd>{{ evalTimingMs === null ? '-' : `${evalTimingMs.toFixed(3)} ms` }}</dd>
      </dl>
      <CiphertextPreview label="result_ct" :ct="resultCt" />
    </section>
  </template>
</template>
