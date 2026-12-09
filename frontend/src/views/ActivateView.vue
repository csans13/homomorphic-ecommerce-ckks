<script setup lang="ts">
import { onMounted, ref } from 'vue'
import CiphertextPreview from '@/components/CiphertextPreview.vue'
import ExchangePanel from '@/components/ExchangePanel.vue'
import StoreFeedback from '@/components/StoreFeedback.vue'
import { useAccountStore } from '@/stores/account'

const store = useAccountStore()
const userId = ref(store.userId || 'user-1')
const profile = ref<'A' | 'B'>('A')
const fileInput = ref<HTMLInputElement | null>(null)

onMounted(() => {
  void store.refreshKeySlots()
})

async function submit(): Promise<void> {
  await store.activate(userId.value, profile.value)
}

async function loadExisting(): Promise<void> {
  store.setUserId(userId.value)
  await store.loadExistingAccount()
}

async function onImportFile(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  const text = await file.text()
  let secretContextB64 = text.trim()
  try {
    const parsed = JSON.parse(text) as { secret_context_b64?: string }
    secretContextB64 = parsed.secret_context_b64 ?? secretContextB64
  } catch {
    // A bare Base64 file is accepted as well.
  }
  store.setUserId(userId.value)
  await store.importSecretBundle(secretContextB64)
  input.value = ''
}
</script>

<template>
  <h1>Aktivasi akun</h1>
  <p class="muted">
    Pembuatan key, enkripsi, dan dekripsi berjalan di client service lokal pada port 8001.
    Secret key tidak pernah keluar dari mesin ini.
  </p>

  <section class="card">
    <form class="row" @submit.prevent="submit">
      <div class="field">
        <label for="user-id">User ID</label>
        <input id="user-id" v-model="userId" required />
      </div>
      <div class="field">
        <label for="profile">Profil CKKS</label>
        <select id="profile" v-model="profile">
          <option value="A">A: N=8192, depth 2</option>
          <option value="B">B: N=16384, depth 5</option>
        </select>
      </div>
      <button type="submit" :disabled="store.loading">
        {{ store.loading ? 'Membuat key…' : 'Buat key & aktivasi' }}
      </button>
      <button class="secondary" type="button" :disabled="store.loading" @click="loadExisting">
        Muat akun yang ada
      </button>
    </form>
    <p class="muted" style="margin-top: 0.5rem">
      Gunakan "Muat akun yang ada" setelah restart backend (key yang sudah disimpan
      client service akan dimuat ulang dan balance terenkripsi diambil kembali).
    </p>
    <p class="muted">
      Key slot tersimpan:
      <strong>{{ store.keySlots.length === 0 ? 'belum ada' : store.keySlots.map((slot) => slot.user_id).join(', ') }}</strong>
      . Tiap user id punya pasangan key sendiri, jadi dua akun bisa didemokan tanpa saling menimpa.
    </p>
    <div class="row">
      <button class="secondary" type="button" :disabled="store.loading" @click="fileInput?.click()">
        Import secret bundle
      </button>
      <input
        ref="fileInput"
        type="file"
        accept="application/json,.json,.txt"
        style="display: none"
        @change="onImportFile"
      />
      <span class="muted">
        Pilih User ID tujuan di atas, lalu impor bundle untuk memulihkan kunci dan membuka saldo/riwayat lama.
      </span>
    </div>
    <StoreFeedback />
  </section>

  <section v-if="store.keys" class="card">
    <h2>Artifact kripto publik</h2>
    <dl class="kv">
      <dt>profil</dt>
      <dd>{{ store.keys.profile }} (N={{ store.keys.poly_modulus_degree }})</dd>
      <dt>coeff mod bits</dt>
      <dd>{{ store.keys.coeff_mod_bit_sizes.join(', ') }}</dd>
      <dt>global scale</dt>
      <dd>2^{{ Math.log2(store.keys.global_scale) }}</dd>
      <dt>fallback dipakai</dt>
      <dd>{{ store.keys.fallback_used ? 'ya' : 'tidak' }}</dd>
    </dl>
    <CiphertextPreview label="public context (params + pk + rk)" :ct="store.keys.public_context_b64" />
    <div class="row" style="margin-top: 0.6rem">
      <button class="secondary" type="button" :disabled="!store.hasLocalKeys" @click="store.exportSecretBundle()">
        Export secret bundle untuk {{ store.userId }}
      </button>
      <span class="muted">
        Export/import berlaku untuk user aktif ({{ store.userId }}); file hasil export memuat
        secret key, jadi simpan offline dan jangan pernah dikirim ke server toko.
      </span>
    </div>
  </section>

  <section v-if="store.balance" class="card">
    <h2>Saldo awal</h2>
    <p class="amount">{{ store.balance.rounded.toFixed(2) }}</p>
    <CiphertextPreview label="balance ciphertext" :ct="store.balance.ct" />
    <p class="muted">
      Nilai hasil dekripsi seharusnya ≈ 0 (aktivasi mengenkripsi nol)
      <template v-if="store.accuracyDelta !== null">
        . Selisih terhadap referensi: {{ store.accuracyDelta.toFixed(4) }}
      </template>
    </p>
    <ExchangePanel />
  </section>
</template>
