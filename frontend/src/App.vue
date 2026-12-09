<script setup lang="ts">
import { RouterLink, RouterView } from 'vue-router'
import { useAccountStore } from '@/stores/account'

const store = useAccountStore()
</script>

<template>
  <header class="topbar">
    <div class="brand">
      <strong>CKKS Store</strong>
      <span class="muted">homomorphic e-commerce</span>
    </div>
    <nav>
      <RouterLink to="/">Aktivasi</RouterLink>
      <RouterLink to="/balance">Saldo</RouterLink>
      <RouterLink to="/topup">Topup</RouterLink>
      <RouterLink to="/transact">Transaksi</RouterLink>
      <RouterLink to="/multiply">Perkalian bebas</RouterLink>
      <RouterLink to="/history">Riwayat</RouterLink>
    </nav>
    <div class="who">
      <span v-if="store.userId">user: {{ store.userId }}</span>
      <span v-else class="muted">belum ada akun</span>
      <span :class="['badge', store.serverReady ? 'badge-ok' : 'badge-warn']">
        {{ store.serverReady ? 'Server siap' : 'Server belum siap' }}
      </span>
    </div>
  </header>

  <main>
    <RouterView />
  </main>
</template>

<style scoped>
.topbar {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem 1.5rem;
  align-items: center;
  padding-bottom: 0.75rem;
  margin-bottom: 1.25rem;
  border-bottom: 1px solid var(--color-border);
}
.brand {
  display: flex;
  flex-direction: column;
  line-height: 1.15;
}
.brand strong {
  font-size: 1.05rem;
}
nav {
  display: flex;
  flex-wrap: wrap;
  gap: 0.85rem;
}
nav a {
  color: var(--color-text);
  opacity: 0.75;
  padding-bottom: 0.15rem;
}
nav a.router-link-active {
  opacity: 1;
  font-weight: 600;
  border-bottom: 2px solid greenyellow;
}
.who {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.8rem;
}
</style>
