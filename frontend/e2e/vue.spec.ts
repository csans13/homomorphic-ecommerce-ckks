import { test, expect } from '@playwright/test'

test('Render kelima layanan toko pada navigasi', async ({ page }) => {
  await page.goto('/')
  const nav = page.getByRole('navigation')
  await expect(nav.getByRole('link', { name: 'Activate' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Balance' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Topup' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Transact' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'History' })).toBeVisible()
})
