<script setup lang="ts">
import { useAccountStore } from '@/stores/account'

const store = useAccountStore()
</script>

<template>
  <details v-if="store.lastExchange" class="exchange">
    <summary>Raw JSON: {{ store.lastExchange.label }}</summary>
    <pre>{{ JSON.stringify(store.lastExchange, null, 2) }}</pre>
  </details>
</template>

<style scoped>
.exchange {
  margin-top: 0.75rem;
  border-top: 1px solid var(--color-border);
  padding-top: 0.5rem;
  font-size: 0.8rem;
}
summary {
  cursor: pointer;
  color: var(--color-text);
  opacity: 0.75;
}
pre {
  max-height: 18rem;
  overflow: auto;
  margin-top: 0.4rem;
  padding: 0.5rem;
  background: var(--color-background);
  border: 1px solid var(--color-border);
  border-radius: 6px;
  font-size: 0.72rem;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
