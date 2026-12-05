import { test, expect } from '@playwright/test'

test('Render kelima layanan toko pada navigasi', async ({ page }) => {
  await page.goto('/')
  const nav = page.getByRole('navigation')
  await expect(nav.getByRole('link', { name: 'Aktivasi' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Saldo' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Topup' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Transaksi' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Riwayat' })).toBeVisible()
})
