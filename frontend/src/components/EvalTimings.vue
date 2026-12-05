<script setup lang="ts">
import { computed } from 'vue'
import { useAccountStore } from '@/stores/account'

const store = useAccountStore()
const rows = computed(() => Object.entries(store.lastEvalMs ?? {}))
</script>

<template>
  <div v-if="rows.length > 0" class="timings">
    <span class="muted">evaluasi server:</span>
    <span v-for="[name, ms] in rows" :key="name" class="chip">{{ name }} {{ ms.toFixed(2) }} ms</span>
  </div>
</template>

<style scoped>
.timings {
  display: flex;
  flex-wrap: wrap;
  gap: 0.35rem;
  align-items: center;
  font-size: 0.75rem;
  margin-top: 0.5rem;
}
.chip {
  border: 1px solid var(--color-border-hover);
  border-radius: 999px;
  padding: 0.05rem 0.45rem;
  font-variant-numeric: tabular-nums;
}
</style>
