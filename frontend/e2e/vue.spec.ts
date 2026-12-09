import { test, expect, type Locator } from '@playwright/test'
import process from 'node:process'

const SERVER_URL = process.env.VITE_SERVER_URL ?? 'http://localhost:8000'
const CLIENT_URL = process.env.VITE_CLIENT_URL ?? 'http://localhost:8001'

async function expectWithin(locator: Locator, expected: number, tolerance = 1): Promise<void> {
  await expect
    .poll(
      async () => {
        const actual = Number(await locator.textContent())
        return Number.isFinite(actual) ? Math.abs(actual - expected) : Number.POSITIVE_INFINITY
      },
      { timeout: 30_000 },
    )
    .toBeLessThan(tolerance)
}

async function browserRequest(
  page: import('@playwright/test').Page,
  url: string,
  path: string,
  init?: RequestInit,
): Promise<{ status: number; text: string }> {
  return page.evaluate(
    async ({ url, path, init }) => {
      const response = await fetch(`${url}${path}`, init)
      return { status: response.status, text: await response.text() }
    },
    { url, path, init },
  )
}

test('Render kelima layanan toko pada navigasi', async ({ page }) => {
  await page.goto('/')
  const nav = page.getByRole('navigation')
  await expect(nav.getByRole('link', { name: 'Aktivasi' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Saldo' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Topup' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Transaksi' })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Perkalian bebas' })).toBeVisible()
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

  await page.reload()
  await expect(page.getByRole('button', { name: 'Import secret bundle' })).toBeVisible()
  await page.getByLabel('User ID').fill(userId)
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

test('Profil B menyelesaikan checkout dengan formula diskon bertingkat', async ({ page }) => {
  test.setTimeout(180_000)
  const userId = `e2e-profile-b-${Date.now()}`

  await page.goto('/')
  await page.getByLabel('User ID').fill(userId)
  await page.getByLabel('Profil CKKS').selectOption('B')
  await page.getByRole('button', { name: 'Buat key & aktivasi' }).click()
  await expect(page.locator('.amount')).toHaveText('0.00', { timeout: 90_000 })
  const artifact = page.locator('section.card').filter({
    has: page.getByRole('heading', { name: 'Artifact kripto publik' }),
  })
  await expect(artifact.locator('.kv dd').first()).toHaveText('B (N=16384)')

  await page.getByRole('link', { name: 'Topup' }).click()
  await page.getByLabel('Nominal (plaintext tetap di sini)').fill('100000')
  await page.getByRole('button', { name: 'Enkripsi & topup' }).click()
  await expectWithin(page.locator('.amount'), 100000, 1)

  await page.getByRole('link', { name: 'Transaksi' }).click()
  await expect(page.locator('#product option[value="PRD-001"]')).toHaveCount(1)
  await page.getByLabel('Produk').selectOption('PRD-001')
  await page.getByLabel('Kode diskon').selectOption('ACUAN10K500')
  await page.getByLabel('Kuantitas').fill('2')
  await page.getByRole('button', { name: 'Enkripsi & beli' }).click()

  const result = page.locator('section.card').filter({
    has: page.getByRole('heading', { name: 'Hasil' }),
  })
  await expectWithin(result.locator('.kv dd').nth(0), 22000)
  await expectWithin(result.locator('.kv dd').nth(3), 78000)
})

test('Perkalian bebas menghitung hasil dan menolak level modulus habis (U07)', async ({ page }) => {
  test.setTimeout(20 * 60_000)
  const userId = `e2e-multiply-${Date.now()}`

  await page.goto('/')
  await page.getByLabel('User ID').fill(userId)
  await page.getByLabel('Profil CKKS').selectOption('B')
  await page.getByRole('button', { name: 'Buat key & aktivasi' }).click()
  await expect(page.locator('.msg-info')).toContainText('Pembuatan key profil B', {
    timeout: 15_000,
  })
  await expect(page.locator('.amount')).toHaveText('0.00', { timeout: 19 * 60_000 })

  await page.getByRole('link', { name: 'Perkalian bebas' }).click()
  await page.getByLabel('Operand A').fill('1.5')
  await page.getByLabel('Operand B').fill('1.5')
  await page.getByRole('button', { name: 'Enkripsi & kalikan' }).click()

  const level = page.locator('#multiply-level')
  const result = page.locator('#multiply-result')
  await expectWithin(result, 2.25, 0.01)
  await expect(level).toHaveText('5')

  for (const expectedLevel of ['4', '3', '2', '1']) {
    await page.getByRole('button', { name: 'Kuadratkan hasil' }).click()
    await expect(level).toHaveText(expectedLevel)
  }

  await page.getByRole('button', { name: 'Kuadratkan hasil' }).click()
  await expect(page.locator('.msg-error')).toContainText('EVALUATION_FAILED')
  await expect(level).toHaveText('1')
  await expect(result).not.toHaveText('-')
})

test('Payload invalid ditolak tanpa mengubah saldo maupun riwayat (U08)', async ({ page }) => {
  test.setTimeout(120_000)
  const userId = `e2e-invalid-${Date.now()}`

  await page.goto('/')
  await page.getByLabel('User ID').fill(userId)
  await page.getByRole('button', { name: 'Buat key & aktivasi' }).click()
  await expect(page.locator('.amount')).toHaveText('0.00', { timeout: 60_000 })

  await page.getByRole('link', { name: 'Topup' }).click()
  await page.getByLabel('Nominal (plaintext tetap di sini)').fill('50000')
  await page.getByRole('button', { name: 'Enkripsi & topup' }).click()
  await expectWithin(page.locator('.amount'), 50000, 1)

  const outcomes = await page.evaluate(async ({ serverUrl, userId }) => {
    const request = async (body: string, contentType = 'application/json') => {
      const response = await fetch(`${serverUrl}/topup`, {
        method: 'POST',
        headers: { 'Content-Type': contentType },
        body,
      })
      const text = await response.text()
      return { status: response.status, text }
    }

    const balancePath = `${serverUrl}/balance/${encodeURIComponent(userId)}`
    const historyPath = `${serverUrl}/transactions/${encodeURIComponent(userId)}`
    const beforeResponse = await fetch(balancePath)
    const before = await beforeResponse.json()
    const historyBeforeResponse = await fetch(historyPath)
    const historyBefore = await historyBeforeResponse.json()
    const malformedJson = await request(
      `{"user_id":"${userId}","amount_ct":`,
    )
    const wrongTypes = await request(JSON.stringify({ user_id: 123, amount_ct: ['bad'] }))
    const invalidBase64 = await request(
      JSON.stringify({ user_id: userId, amount_ct: '%%%not_base64%%%' }),
    )
    const corruptedCiphertext = await request(
      JSON.stringify({
        user_id: userId,
        amount_ct: btoa('invalid-tenseal-ciphertext'),
      }),
    )
    const errorCode = (text: string) => {
      try {
        return JSON.parse(text).error.code as string
      } catch {
        return ''
      }
    }
    const afterResponse = await fetch(balancePath)
    const after = await afterResponse.json()
    const historyResponse = await fetch(historyPath)
    const history = await historyResponse.json()

    return {
      errors: [malformedJson, wrongTypes, invalidBase64, corruptedCiphertext].map((item) => ({
        status: item.status,
        code: errorCode(item.text),
      })),
      before: { balance_ct: before.balance_ct, version: before.version },
      after: { balance_ct: after.balance_ct, version: after.version },
      historyBeforeCount: historyBefore.transactions.length,
      historyCount: history.transactions.length,
    }
  }, { serverUrl: SERVER_URL, userId })

  expect(outcomes.errors).toEqual([
    { status: 400, code: 'INVALID_PAYLOAD' },
    { status: 400, code: 'INVALID_PAYLOAD' },
    { status: 400, code: 'INVALID_BASE64' },
    { status: 400, code: 'INVALID_CRYPTO_ARTIFACT' },
  ])
  expect(outcomes.after).toEqual(outcomes.before)
  expect(outcomes.historyCount).toBe(outcomes.historyBeforeCount)
})

test('Akun belum aktif ditolak di saldo, topup, transaksi, dan riwayat (U10)', async ({ page }) => {
  test.setTimeout(120_000)
  const userId = `e2e-unactivated-${Date.now()}`

  await page.goto('/')
  const generated = await browserRequest(page, CLIENT_URL, '/keys/generate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ user_id: userId, profile: 'A' }),
  })
  expect(generated.status).toBe(200)
  await page.evaluate((id) => localStorage.setItem('ckks.user_id', id), userId)
  await page.reload()

  await page.getByRole('link', { name: 'Saldo' }).click()
  await expect(page.locator('.msg-error')).toContainText('404 Not Found', { timeout: 30_000 })

  await page.getByRole('link', { name: 'Topup' }).click()
  await page.getByLabel('Nominal (plaintext tetap di sini)').fill('10000')
  await page.getByRole('button', { name: 'Enkripsi & topup' }).click()
  await expect(page.locator('.msg-error')).toContainText('USER_NOT_FOUND', { timeout: 30_000 })

  await page.getByRole('link', { name: 'Transaksi' }).click()
  await expect(page.locator('#product option[value="PRD-001"]')).toHaveCount(1)
  await page.getByLabel('Produk').selectOption('PRD-001')
  await page.getByLabel('Kuantitas').fill('1')
  await page.getByRole('button', { name: 'Enkripsi & beli' }).click()
  await expect(page.locator('.msg-error')).toContainText('USER_NOT_FOUND', { timeout: 30_000 })

  await page.getByRole('link', { name: 'Riwayat' }).click()
  await expect(page.locator('.msg-error')).toContainText('USER_NOT_FOUND', { timeout: 30_000 })
})

test('Server menerima ciphertext dari akun lain dan mencatat evaluasi (U09)', async ({ page }) => {
  test.setTimeout(180_000)
  const userA = `e2e-key-a-${Date.now()}`
  const userB = `e2e-key-b-${Date.now()}`

  await page.goto('/')
  await page.getByLabel('User ID').fill(userA)
  await page.getByRole('button', { name: 'Buat key & aktivasi' }).click()
  await expect(page.locator('.amount')).toHaveText('0.00', { timeout: 60_000 })

  await page.getByLabel('User ID').fill(userB)
  await page.getByRole('button', { name: 'Buat key & aktivasi' }).click()
  await expect(page.locator('.amount')).toHaveText('0.00', { timeout: 60_000 })

  const result = await page.evaluate(async ({ clientUrl, serverUrl, userA, userB }) => {
    const encrypt = async (values: number[]) => {
      const response = await fetch(`${clientUrl}/encrypt`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_id: userA, values }),
      })
      if (!response.ok) throw new Error(`encrypt failed: ${response.status}`)
      return (await response.json()).ciphertext_b64 as string
    }
    const [quantityCt, metaCt] = await Promise.all([encrypt([2]), encrypt([1, 2, 0])])
    const balanceBeforeResponse = await fetch(`${serverUrl}/balance/${encodeURIComponent(userB)}`)
    const balanceBefore = await balanceBeforeResponse.json()
    const response = await fetch(`${serverUrl}/transact`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        user_id: userB,
        product_id: 'PRD-001',
        discount_code: null,
        quantity_ct: quantityCt,
        meta_ct: metaCt,
      }),
    })
    const text = await response.text()
    const balanceAfterResponse = await fetch(`${serverUrl}/balance/${encodeURIComponent(userB)}`)
    const balanceAfter = await balanceAfterResponse.json()
    return {
      status: response.status,
      body: text,
      balanceVersionBefore: balanceBefore.version,
      balanceVersionAfter: balanceAfter.version,
    }
  }, { clientUrl: CLIENT_URL, serverUrl: SERVER_URL, userA, userB })

  expect([200, 400]).toContain(result.status)
  const versionDelta = result.balanceVersionAfter - result.balanceVersionBefore
  expect([0, 1]).toContain(versionDelta)
  expect(versionDelta === 1).toBe(result.status === 200)
  expect(result.body.includes('"total_ct"')).toBe(result.status === 200)
})
