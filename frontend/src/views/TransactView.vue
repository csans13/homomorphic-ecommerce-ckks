<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import CiphertextPreview from '@/components/CiphertextPreview.vue'
import EvalTimings from '@/components/EvalTimings.vue'
import ExchangePanel from '@/components/ExchangePanel.vue'
import StoreFeedback from '@/components/StoreFeedback.vue'
import { useAccountStore } from '@/stores/account'

const store = useAccountStore()

const productId = ref('')
const discountCode = ref('')
const quantity = ref(1)
const decryptedTotal = ref<number | null>(null)

onMounted(async () => {
  await store.loadCatalog()
  productId.value = store.catalog[0]?.product_id ?? ''
})

const product = computed(
  () => store.catalog.find((item) => item.product_id === productId.value) ?? null,
)
const discounts = computed(() => product.value?.discount_codes ?? [])
const discount = computed(
  () => discounts.value.find((item) => item.code === discountCode.value) ?? null,
)

watch(productId, () => {
  discountCode.value = ''
  decryptedTotal.value = null
})

const reference = computed(() => {
  if (!product.value) return null
  const percent = discount.value?.percent ?? 0
  const fixed = discount.value?.amount ?? 0
  return product.value.unit_price * quantity.value * (1 - percent) - fixed
})

const absoluteError = computed(() => {
  if (decryptedTotal.value === null || reference.value === null) return null
  return Math.abs(decryptedTotal.value - reference.value)
})

async function submit(): Promise<void> {
  if (!product.value) return
  decryptedTotal.value = await store.transact(product.value, discount.value, quantity.value)
}
</script>

<template>
  <h1>Transaksi</h1>

  <p v-if="!store.userId" class="card">
    Belum ada akun. <RouterLink to="/">Aktivasi dulu</RouterLink>.
  </p>

  <template v-else>
    <section class="card">
      <form class="row" @submit.prevent="submit">
        <div class="field">
          <label for="product">Produk</label>
          <select id="product" v-model="productId">
            <option v-for="item in store.catalog" :key="item.product_id" :value="item.product_id">
              {{ item.name }} - {{ item.unit_price }}
            </option>
          </select>
        </div>
        <div class="field">
          <label for="discount">Kode diskon</label>
          <select id="discount" v-model="discountCode">
            <option value="">tanpa diskon</option>
            <option v-for="item in discounts" :key="item.code" :value="item.code">
              {{ item.code }} ({{ item.percent * 100 }}% + {{ item.amount }})
            </option>
          </select>
        </div>
        <div class="field">
          <label for="qty">Kuantitas</label>
          <input id="qty" v-model.number="quantity" type="number" step="0.01" min="0.01" required />
        </div>
        <button type="submit" :disabled="store.loading || !product">
          {{ store.loading ? 'Mengevaluasi…' : 'Enkripsi & beli' }}
        </button>
      </form>

      <p v-if="reference !== null" class="muted" style="margin-top: 0.5rem">
        referensi lokal (tanpa enkripsi): {{ reference.toFixed(2) }}
      </p>
      <StoreFeedback />
    </section>

    <section v-if="store.balance" class="card">
      <h2>Hasil</h2>
      <dl class="kv">
        <dt>total hasil dekripsi</dt>
        <dd>{{ decryptedTotal === null ? '-' : decryptedTotal.toFixed(2) }}</dd>
        <dt>total referensi</dt>
        <dd>{{ reference === null ? '-' : reference.toFixed(2) }}</dd>
        <dt>absolute error</dt>
        <dd>{{ absoluteError === null ? '-' : absoluteError.toExponential(3) }}</dd>
        <dt>saldo</dt>
        <dd>{{ store.balance.rounded.toFixed(2) }}</dd>
        <template v-if="store.expectedBalance !== null">
          <dt>saldo referensi</dt>
          <dd>{{ store.expectedBalance.toFixed(2) }}</dd>
          <dt>selisih saldo</dt>
          <dd>{{ (store.accuracyDelta ?? 0).toFixed(4) }}</dd>
        </template>
      </dl>

      <p v-if="store.balance.rounded < 0" class="msg msg-error">
        Saldo negatif: pembelian ini melebihi saldo yang tersedia. Server tetap memprosesnya karena
        pengecekan kecukupan secara homomorfik di luar cakupan tugas.
      </p>

      <CiphertextPreview label="balance_ct" :ct="store.balance.ct" />
      <EvalTimings />
      <ExchangePanel />
    </section>
  </template>
</template>
