import { test, expect, type Locator } from '@playwright/test'

async function expectWithin(locator: Locator, expected: number, tolerance = 1): Promise<void> {
  await expect
    .poll(
      async () => Math.abs(Number(await locator.textContent()) - expected),
      { timeout: 30_000 },
    )
    .toBeLessThan(tolerance)
}

test('Render kelima layanan toko pada navigasi', async ({ page }) => {
  await page.goto('/')
  const nav = page.getByRole('navigation')
  await expect(nav.getByRole('link', { name: 'Aktivasi' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Saldo' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Topup' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Transaksi' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Riwayat' })).toBeVisible()
})

test('Aktivasi, topup desimal, transaksi diskon, dan riwayat', async ({ page }) => {
  test.setTimeout(120_000)
  const userId = `e2e-${Date.now()}`

  await page.goto('/')
  await page.getByLabel('User ID').fill(userId)
  await page.getByRole('button', { name: 'Buat key & aktivasi' }).click()
  await expect(page.locator('.amount')).toHaveText('0.00', { timeout: 60_000 })
  await expect(page.getByText(`Akun ${userId} active`, { exact: false })).toBeVisible()

  await page.getByRole('link', { name: 'Saldo' }).click()
  await expect(page.locator('.amount')).toHaveText('0.00', { timeout: 30_000 })
  await expect(page.getByRole('heading', { name: 'Ciphertext tersimpan' })).toBeVisible()

  await page.getByRole('link', { name: 'Topup' }).click()
  const topups = [
    { amount: '100000', expected: 100000 },
    { amount: '25000', expected: 125000 },
    { amount: '1234.56', expected: 126234.56 },
  ]
  for (const topup of topups) {
    await page.getByLabel('Nominal (plaintext tetap di sini)').fill(topup.amount)
    await page.getByRole('button', { name: 'Enkripsi & topup' }).click()
    await expectWithin(page.locator('.amount'), topup.expected, 0.1)
  }

  await page.getByRole('link', { name: 'Transaksi' }).click()
  await expect(page.locator('#product option[value="PRD-001"]')).toHaveCount(1)
  await page.getByLabel('Produk').selectOption('PRD-001')
  await page.getByLabel('Kuantitas').fill('2')

  const result = page.locator('section.card').filter({
    has: page.getByRole('heading', { name: 'Hasil' }),
  })
  const values = result.locator('.kv dd')
  const purchases = [
    { code: 'HEMAT10', total: 22500, balance: 103734.56 },
    { code: 'POTONG500', total: 24500, balance: 79234.56 },
    { code: 'KOMBO15K1000', total: 20250, balance: 58984.56 },
  ]
  for (const purchase of purchases) {
    await page.getByLabel('Kode diskon').selectOption(purchase.code)
    await page.getByRole('button', { name: 'Enkripsi & beli' }).click()
    await expectWithin(values.nth(0), purchase.total)
    await expectWithin(values.nth(3), purchase.balance)
  }

  await page.getByRole('link', { name: 'Riwayat' }).click()
  for (const purchase of purchases) {
    const transaction = page.getByRole('row').filter({ hasText: purchase.code })
    await expect(transaction).toContainText('USB-C Hub Adapter (Acuan Spek)')
    await expectWithin(transaction.locator('td').last(), purchase.total)
  }
})

test('Transaksi melebihi saldo menghasilkan saldo negatif', async ({ page }) => {
  test.setTimeout(120_000)
  const userId = `e2e-overdraw-${Date.now()}`

  await page.goto('/')
  await page.getByLabel('User ID').fill(userId)
  await page.getByRole('button', { name: 'Buat key & aktivasi' }).click()
  await expect(page.locator('.amount')).toHaveText('0.00', { timeout: 60_000 })

  await page.getByRole('link', { name: 'Topup' }).click()
  await page.getByLabel('Nominal (plaintext tetap di sini)').fill('10000')
  await page.getByRole('button', { name: 'Enkripsi & topup' }).click()
  await expectWithin(page.locator('.amount'), 10000, 0.1)

  await page.getByRole('link', { name: 'Transaksi' }).click()
  await expect(page.locator('#product option[value="PRD-001"]')).toHaveCount(1)
  await page.getByLabel('Produk').selectOption('PRD-001')
  await page.getByLabel('Kuantitas').fill('2')
  await page.getByRole('button', { name: 'Enkripsi & beli' }).click()

  const result = page.locator('section.card').filter({
    has: page.getByRole('heading', { name: 'Hasil' }),
  })
  const values = result.locator('.kv dd')
  await expectWithin(values.nth(0), 25000)
  await expectWithin(values.nth(3), -15000)
  await expect(result).toContainText('Saldo negatif')
})

test('Ekspor lalu impor secret bundle memulihkan saldo dan riwayat', async ({ page }, testInfo) => {
  test.setTimeout(120_000)
  const userId = `e2e-import-${Date.now()}`

  await page.goto('/')
  await page.getByLabel('User ID').fill(userId)
  await page.getByRole('button', { name: 'Buat key & aktivasi' }).click()
  await expect(page.locator('.amount')).toHaveText('0.00', { timeout: 60_000 })

  await page.getByRole('link', { name: 'Topup' }).click()
  await page.getByLabel('Nominal (plaintext tetap di sini)').fill('20000')
  await page.getByRole('button', { name: 'Enkripsi & topup' }).click()
  await expectWithin(page.locator('.amount'), 20000, 0.1)

  await page.getByRole('link', { name: 'Transaksi' }).click()
  await expect(page.locator('#product option[value="PRD-001"]')).toHaveCount(1)
  await page.getByLabel('Produk').selectOption('PRD-001')
  await page.getByLabel('Kuantitas').fill('1')
  await page.getByRole('button', { name: 'Enkripsi & beli' }).click()
  const result = page.locator('section.card').filter({
    has: page.getByRole('heading', { name: 'Hasil' }),
  })
  await expectWithin(result.locator('.kv dd').nth(3), 7500)

  await page.getByRole('link', { name: 'Aktivasi' }).click()
  const downloadPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: `Export secret bundle untuk ${userId}` }).click()
  const download = await downloadPromise
  const bundlePath = testInfo.outputPath('secret-bundle.json')
  await download.saveAs(bundlePath)

  await page.locator('input[type="file"]').setInputFiles(bundlePath)
  await expect(
    page.getByText(`Secret bundle untuk ${userId} berhasil diimport`, { exact: false }),
  ).toBeVisible({ timeout: 30_000 })
  await expectWithin(page.locator('.amount'), 7500)

  await page.getByRole('link', { name: 'Riwayat' }).click()
  await expect(
    page.getByRole('row').filter({ hasText: 'USB-C Hub Adapter (Acuan Spek)' }),
  ).toHaveCount(1)
})

test('Muat akun yang dipilih tetap memakai kunci dan saldo akun tersebut', async ({ page }) => {
  test.setTimeout(180_000)
  const userA = `e2e-user-a-${Date.now()}`
  const userB = `e2e-user-b-${Date.now()}`

  await page.goto('/')
  await page.getByLabel('User ID').fill(userA)
  await page.getByRole('button', { name: 'Buat key & aktivasi' }).click()
  await expect(page.locator('.amount')).toHaveText('0.00', { timeout: 60_000 })

  await page.getByRole('link', { name: 'Topup' }).click()
  await page.getByLabel('Nominal (plaintext tetap di sini)').fill('10000')
  await page.getByRole('button', { name: 'Enkripsi & topup' }).click()
  await expectWithin(page.locator('.amount'), 10000, 0.1)

  await page.getByRole('link', { name: 'Aktivasi' }).click()
  await page.getByLabel('User ID').fill(userB)
  await page.getByRole('button', { name: 'Buat key & aktivasi' }).click()
  await expect(page.locator('.amount')).toHaveText('0.00', { timeout: 60_000 })

  await page.getByRole('link', { name: 'Topup' }).click()
  await page.getByLabel('Nominal (plaintext tetap di sini)').fill('25000')
  await page.getByRole('button', { name: 'Enkripsi & topup' }).click()
  await expectWithin(page.locator('.amount'), 25000, 0.1)

  await page.getByRole('link', { name: 'Aktivasi' }).click()
  await page.getByLabel('User ID').fill(userA)
  await page.getByRole('button', { name: 'Muat akun yang ada' }).click()
  await expectWithin(page.locator('.amount'), 10000)
  await expect(page.getByText(`Key tersimpan untuk ${userA} dimuat`, { exact: false })).toBeVisible()

  await page.getByRole('link', { name: 'Aktivasi' }).click()
  await page.getByLabel('User ID').fill(userB)
  await page.getByRole('button', { name: 'Muat akun yang ada' }).click()
  await expectWithin(page.locator('.amount'), 25000)
  await expect(page.getByText(`Key tersimpan untuk ${userB} dimuat`, { exact: false })).toBeVisible()
})
