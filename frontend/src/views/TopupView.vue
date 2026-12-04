<script setup lang="ts">
import { ref } from 'vue'
import { RouterLink } from 'vue-router'
import CiphertextPreview from '@/components/CiphertextPreview.vue'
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
    No account yet. <RouterLink to="/">Activate one first</RouterLink>.
  </p>

  <template v-else>
    <section class="card">
      <form class="row" @submit.prevent="submit">
        <div class="field">
          <label for="amount">Amount (plaintext stays here)</label>
          <input id="amount" v-model.number="amount" type="number" step="0.01" min="0.01" required />
        </div>
        <button type="submit" :disabled="store.loading">
          {{ store.loading ? 'Encrypting…' : 'Encrypt & topup' }}
        </button>
      </form>
      <p class="muted" style="margin-top: 0.5rem">
        The amount is encrypted by the client service; only the ciphertext is sent to the server.
      </p>
      <StoreFeedback />
    </section>

    <section v-if="store.balance" class="card">
      <h2>Balance after topup</h2>
      <p class="amount" :class="{ negative: store.balance.rounded < 0 }">
        {{ store.balance.rounded.toFixed(2) }}
      </p>
      <p class="muted">raw decrypted value: {{ store.balance.raw }}</p>
      <CiphertextPreview label="balance_ct" :ct="store.balance.ct" />
      <ExchangePanel />
    </section>
  </template>
</template>
