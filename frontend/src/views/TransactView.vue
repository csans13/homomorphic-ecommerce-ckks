<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import CiphertextPreview from '@/components/CiphertextPreview.vue'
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
  <h1>Transact</h1>

  <p v-if="!store.userId" class="card">
    No account yet. <RouterLink to="/">Activate one first</RouterLink>.
  </p>

  <template v-else>
    <section class="card">
      <form class="row" @submit.prevent="submit">
        <div class="field">
          <label for="product">Product</label>
          <select id="product" v-model="productId">
            <option v-for="item in store.catalog" :key="item.product_id" :value="item.product_id">
              {{ item.name }} - {{ item.unit_price }}
            </option>
          </select>
        </div>
        <div class="field">
          <label for="discount">Discount code</label>
          <select id="discount" v-model="discountCode">
            <option value="">no discount</option>
            <option v-for="item in discounts" :key="item.code" :value="item.code">
              {{ item.code }} ({{ item.percent * 100 }}% + {{ item.amount }})
            </option>
          </select>
        </div>
        <div class="field">
          <label for="qty">Quantity</label>
          <input id="qty" v-model.number="quantity" type="number" step="0.01" min="0.01" required />
        </div>
        <button type="submit" :disabled="store.loading || !product">
          {{ store.loading ? 'Evaluating…' : 'Encrypt & buy' }}
        </button>
      </form>

      <p v-if="reference !== null" class="muted" style="margin-top: 0.5rem">
        local reference (no encryption): {{ reference.toFixed(2) }}
      </p>
      <StoreFeedback />
    </section>

    <section v-if="store.balance" class="card">
      <h2>Result</h2>
      <dl class="kv">
        <dt>decrypted total</dt>
        <dd>{{ decryptedTotal === null ? '-' : decryptedTotal.toFixed(2) }}</dd>
        <dt>reference total</dt>
        <dd>{{ reference === null ? '-' : reference.toFixed(2) }}</dd>
        <dt>absolute error</dt>
        <dd>{{ absoluteError === null ? '-' : absoluteError.toExponential(3) }}</dd>
        <dt>balance</dt>
        <dd>{{ store.balance.rounded.toFixed(2) }}</dd>
      </dl>

      <p v-if="store.balance.rounded < 0" class="msg msg-error">
        Balance is negative: this purchase exceeded the available balance. The server still
        applied it because homomorphic sufficiency checks are out of scope.
      </p>

      <CiphertextPreview label="balance_ct" :ct="store.balance.ct" />
      <ExchangePanel />
    </section>
  </template>
</template>
