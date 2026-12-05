<script setup lang="ts">
import { ref } from 'vue'
import { RouterLink } from 'vue-router'
import CiphertextPreview from '@/components/CiphertextPreview.vue'
import EvalTimings from '@/components/EvalTimings.vue'
import ExchangePanel from '@/components/ExchangePanel.vue'
import StoreFeedback from '@/components/StoreFeedback.vue'
import { useAccountStore } from '@/stores/account'

const store = useAccountStore()
const amount = ref(1000)

async function submit(): Promise<void> {
  await store.topup(Number(amount.value))
}
</script>

<template>
  <h1>Topup</h1>

  <p v-if="!store.userId" class="card">
    Belum ada akun. <RouterLink to="/">Aktivasi dulu</RouterLink>.
  </p>

  <template v-else>
    <section class="card">
      <form class="row" @submit.prevent="submit">
        <div class="field">
          <label for="amount">Nominal (plaintext tetap di sini)</label>
          <input id="amount" v-model.number="amount" type="number" step="0.01" min="0.01" required />
        </div>
        <button type="submit" :disabled="store.loading">
          {{ store.loading ? 'Mengenkripsi…' : 'Enkripsi & topup' }}
        </button>
      </form>
      <p class="muted" style="margin-top: 0.5rem">
        Nominal dienkripsi oleh client service; hanya ciphertext yang dikirim ke server.
      </p>
      <StoreFeedback />
    </section>

    <section v-if="store.balance" class="card">
      <h2>Saldo setelah topup</h2>
      <p class="amount" :class="{ negative: store.balance.rounded < 0 }">
        {{ store.balance.rounded.toFixed(2) }}
      </p>
      <p class="muted">nilai dekripsi mentah: {{ store.balance.raw }}</p>
      <p v-if="store.expectedBalance !== null" class="muted">
        referensi plaintext: {{ store.expectedBalance.toFixed(2) }} ·
        selisih: {{ (store.accuracyDelta ?? 0).toFixed(4) }}
      </p>
      <CiphertextPreview label="balance_ct" :ct="store.balance.ct" />
      <EvalTimings />
      <ExchangePanel />
    </section>
  </template>
</template>
