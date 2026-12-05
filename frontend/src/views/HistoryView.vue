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
  <h1>Riwayat transaksi</h1>

  <p v-if="!store.userId" class="card">
    Belum ada akun. <RouterLink to="/">Aktivasi dulu</RouterLink>.
  </p>

  <template v-else>
    <section class="card">
      <div class="row" style="justify-content: space-between">
        <p class="muted">
          Setiap baris dikembalikan sebagai ciphertext; produk, kuantitas, dan diskon dipulihkan
          dengan mendekripsi vektor metadata di client.
        </p>
        <button class="secondary" type="button" :disabled="store.loading" @click="store.loadHistory()">
          {{ store.loading ? 'Memuat…' : 'Muat ulang' }}
        </button>
      </div>
      <StoreFeedback />
    </section>

    <section v-if="store.history.length > 0" class="card">
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>tx</th>
            <th>waktu</th>
            <th>produk</th>
            <th>qty</th>
            <th>diskon</th>
            <th>total</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="entry in store.history" :key="entry.txId">
            <td>{{ entry.seq ?? '-' }}</td>
            <td><code>{{ entry.txId.slice(0, 12) }}…</code></td>
            <td class="muted">{{ entry.createdAt ?? '-' }}</td>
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
