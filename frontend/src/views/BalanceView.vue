<script setup lang="ts">
import { onMounted } from 'vue'
import { RouterLink } from 'vue-router'
import CiphertextPreview from '@/components/CiphertextPreview.vue'
import ExchangePanel from '@/components/ExchangePanel.vue'
import StoreFeedback from '@/components/StoreFeedback.vue'
import { useAccountStore } from '@/stores/account'

const store = useAccountStore()

onMounted(() => {
  if (store.userId) void store.refreshBalance()
})
</script>

<template>
  <h1>Balance</h1>

  <p v-if="!store.userId" class="card">
    No account yet. <RouterLink to="/">Activate one first</RouterLink>.
  </p>

  <template v-else>
    <section class="card">
      <div class="row" style="justify-content: space-between">
        <div>
          <p class="muted">user {{ store.userId }}</p>
          <p v-if="store.balance" class="amount" :class="{ negative: store.balance.rounded < 0 }">
            {{ store.balance.rounded.toFixed(2) }}
          </p>
          <p v-else class="muted">no balance loaded</p>
          <p v-if="store.balance" class="muted">
            raw decrypted value: {{ store.balance.raw }} (client service rounds to 2 dp)
          </p>
        </div>
        <button class="secondary" type="button" :disabled="store.loading" @click="store.refreshBalance()">
          {{ store.loading ? 'Refreshing…' : 'Refresh from server' }}
        </button>
      </div>
      <StoreFeedback />
    </section>

    <section v-if="store.balance" class="card">
      <h2>Stored ciphertext</h2>
      <CiphertextPreview label="balance_ct" :ct="store.balance.ct" />
      <p class="muted">
        The server stores and returns only this ciphertext; the plaintext exists in the browser
        after decryption by the client service.
      </p>
      <ExchangePanel />
    </section>
  </template>
</template>
