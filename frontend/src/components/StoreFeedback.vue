<script setup lang="ts">
import { useAccountStore } from '@/stores/account'

const store = useAccountStore()
</script>

<template>
  <p v-if="store.error" class="msg msg-error">{{ store.error }}</p>
  <p v-else-if="store.status" class="msg msg-info">{{ store.status }}</p>
</template>
