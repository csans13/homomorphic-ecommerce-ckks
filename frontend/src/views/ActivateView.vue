<script setup lang="ts">
import { ref } from 'vue'
import CiphertextPreview from '@/components/CiphertextPreview.vue'
import ExchangePanel from '@/components/ExchangePanel.vue'
import StoreFeedback from '@/components/StoreFeedback.vue'
import { useAccountStore } from '@/stores/account'

const store = useAccountStore()
const userId = ref(store.userId || 'user-1')
const profile = ref<'A' | 'B'>('A')

async function submit(): Promise<void> {
  await store.activate(userId.value, profile.value)
}

function exportPublicBundle(): void {
  if (!store.keys) return
  const blob = new Blob([JSON.stringify(store.keys, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `${store.userId}-public-bundle.json`
  link.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <h1>Activate account</h1>
  <p class="muted">
    Key generation, encryption, and decryption happen in the local client service on port 8001.
    The secret key never leaves this machine.
  </p>

  <section class="card">
    <form class="row" @submit.prevent="submit">
      <div class="field">
        <label for="user-id">User ID</label>
        <input id="user-id" v-model="userId" required />
      </div>
      <div class="field">
        <label for="profile">CKKS profile</label>
        <select id="profile" v-model="profile">
          <option value="A">A: N=8192, depth 2</option>
          <option value="B">B: N=16384, depth 5</option>
        </select>
      </div>
      <button type="submit" :disabled="store.loading">
        {{ store.loading ? 'Generating keys…' : 'Generate keys & activate' }}
      </button>
    </form>
    <StoreFeedback />
  </section>

  <section v-if="store.keys" class="card">
    <h2>Public crypto artifacts</h2>
    <dl class="kv">
      <dt>profile:</dt>
      <dd>{{ store.keys.profile }} (N={{ store.keys.poly_modulus_degree }})</dd>
      <dt>coeff mod bits:</dt>
      <dd>{{ store.keys.coeff_mod_bit_sizes.join(', ') }}</dd>
      <dt>global scale:</dt>
      <dd>2^{{ Math.log2(store.keys.global_scale) }}</dd>
      <dt>fallback used:</dt>
      <dd>{{ store.keys.fallback_used ? 'yes' : 'no' }}</dd>
    </dl>
    <CiphertextPreview label="public context (params + pk + rk)" :ct="store.keys.public_context_b64" />
    <div class="row" style="margin-top: 0.6rem">
      <button class="secondary" type="button" @click="exportPublicBundle">
        Export public bundle (JSON)
      </button>
      <span class="muted">Secret key stays in the client service; import/export endpoints are not available yet.</span>
    </div>
  </section>

  <section v-if="store.balance" class="card">
    <h2>Initial balance</h2>
    <p class="amount">{{ store.balance.rounded.toFixed(2) }}</p>
    <CiphertextPreview label="balance ciphertext" :ct="store.balance.ct" />
    <p class="muted">Decrypted value should be ≈ 0 (activation encrypts zero).</p>
    <ExchangePanel />
  </section>
</template>
