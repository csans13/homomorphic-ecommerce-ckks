<script setup lang="ts">
import { computed, ref } from 'vue'

const props = defineProps<{ ct: string; label?: string }>()

const copied = ref(false)
const short = computed(() =>
  props.ct.length > 48 ? `${props.ct.slice(0, 48)}…` : props.ct,
)

async function copy(): Promise<void> {
  await navigator.clipboard.writeText(props.ct)
  copied.value = true
  window.setTimeout(() => {
    copied.value = false
  }, 1200)
}
</script>

<template>
  <div class="ct">
    <div class="head">
      <span class="label">{{ label ?? 'ciphertext' }}</span>
      <span class="muted">{{ ct.length }} karakter</span>
      <button class="copy" type="button" @click="copy">{{ copied ? 'tersalin' : 'salin' }}</button>
    </div>
    <code>{{ short }}</code>
  </div>
</template>

<style scoped>
.ct {
  border: 1px solid var(--color-border);
  border-radius: 6px;
  padding: 0.4rem 0.55rem;
  background: var(--color-background);
  overflow-wrap: anywhere;
}
.head {
  display: flex;
  gap: 0.5rem;
  align-items: baseline;
  font-size: 0.75rem;
  margin-bottom: 0.2rem;
}
.label {
  font-weight: 600;
}
.muted {
  color: var(--color-text);
  opacity: 0.6;
}
.copy {
  margin-left: auto;
  font-size: 0.7rem;
  background: none;
  border: 1px solid var(--color-border-hover);
  border-radius: 4px;
  color: inherit;
  padding: 0 0.35rem;
  cursor: pointer;
}
code {
  font-size: 0.78rem;
  opacity: 0.85;
}
</style>
