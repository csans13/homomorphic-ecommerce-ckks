<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { RouterLink } from 'vue-router'
import CiphertextPreview from '@/components/CiphertextPreview.vue'
import ExchangePanel from '@/components/ExchangePanel.vue'
import StoreFeedback from '@/components/StoreFeedback.vue'
import { useAccountStore } from '@/stores/account'

const store = useAccountStore()

const delta = computed(() => {
  if (store.accuracyDelta === null) return null
  return store.accuracyDelta
})

onMounted(() => {
  if (store.userId) void store.refreshBalance()
})
</script>

<template>
  <h1>Saldo</h1>

  <p v-if="!store.userId" class="card">
    Belum ada akun. <RouterLink to="/">Aktivasi dulu</RouterLink>.
  </p>

  <template v-else>
    <section class="card">
      <div class="row" style="justify-content: space-between">
        <div>
          <p class="muted">user {{ store.userId }}</p>
          <p v-if="store.balance" class="amount" :class="{ negative: store.balance.rounded < 0 }">
            {{ store.balance.rounded.toFixed(2) }}
          </p>
          <p v-else class="muted">balance belum dimuat</p>
          <p v-if="store.balance" class="muted">
            nilai dekripsi mentah: {{ store.balance.raw }} (client service membulatkan 2 desimal)
          </p>
          <p v-if="store.balance" class="muted">
            versi ciphertext: {{ store.balance.version ?? '-' }}
            <template v-if="store.balance.updatedAt">· diperbarui {{ store.balance.updatedAt }}</template>
          </p>
          <p v-if="delta !== null" class="muted">
            selisih terhadap referensi plaintext: {{ delta.toFixed(4) }}
          </p>
        </div>
        <button class="secondary" type="button" :disabled="store.loading" @click="store.refreshBalance()">
          {{ store.loading ? 'Memuat ulang…' : 'Muat ulang dari server' }}
        </button>
      </div>
      <StoreFeedback />
    </section>

    <section v-if="store.balance" class="card">
      <h2>Ciphertext tersimpan</h2>
      <CiphertextPreview label="balance_ct" :ct="store.balance.ct" />
      <p class="muted">
        Server hanya menyimpan dan mengembalikan ciphertext ini; plaintext baru muncul di browser
        setelah didekripsi oleh client service.
      </p>
      <ExchangePanel />
    </section>
  </template>
</template>
