<script setup lang="ts">
import { onMounted } from 'vue'
import { RouterLink } from 'vue-router'
import CiphertextPreview from '@/components/CiphertextPreview.vue'
import ExchangePanel from '@/components/ExchangePanel.vue'
import StoreFeedback from '@/components/StoreFeedback.vue'
import { useAccountStore } from '@/stores/account'

const store = useAccountStore()

onMounted(() => {
  if (store.userId) void store.loadHistory()
})
</script>

<template>
  <h1>Transaction history</h1>

  <p v-if="!store.userId" class="card">
    No account yet. <RouterLink to="/">Activate one first</RouterLink>.
  </p>

  <template v-else>
    <section class="card">
      <div class="row" style="justify-content: space-between">
        <p class="muted">
          Rows come back as ciphertext; the product, quantity, and discount are recovered by
          decrypting the metadata vector on the client.
        </p>
        <button class="secondary" type="button" :disabled="store.loading" @click="store.loadHistory()">
          {{ store.loading ? 'Loading…' : 'Reload' }}
        </button>
      </div>
      <StoreFeedback />
    </section>

    <section v-if="store.history.length > 0" class="card">
      <table>
        <thead>
          <tr>
            <th>tx</th>
            <th>product</th>
            <th>qty</th>
            <th>discount</th>
            <th>total</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="entry in store.history" :key="entry.txId">
            <td><code>{{ entry.txId.slice(0, 8) }}…</code></td>
            <td>{{ entry.productName }}</td>
            <td>{{ entry.quantity }}</td>
            <td>{{ entry.discountCode ?? '-' }}</td>
            <td>{{ entry.totalRaw.toFixed(2) }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section v-for="entry in store.history" :key="entry.txId" class="card">
      <h2>{{ entry.txId }}</h2>
      <CiphertextPreview label="meta_ct (product id, qty, discount id)" :ct="entry.metaCt" />
      <div style="margin-top: 0.5rem">
        <CiphertextPreview label="total_ct" :ct="entry.totalCt" />
      </div>
    </section>

    <ExchangePanel />
  </template>
</template>
