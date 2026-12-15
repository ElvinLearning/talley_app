// A receipt photo taken on the phone fills store, total and date, then saves to the job.
import { test, expect } from '@playwright/test'
import fs from 'node:fs'

const headers = { 'X-Talley-Request': '1' }
async function login(request, username) {
  const response = await request.post('/api/auth/login', { headers, data: { username, password: process.env.TALLEY_DEMO_PASSWORD } })
  expect(response.ok()).toBeTruthy()
}

test('receipt photo is read and pre-fills the form', async ({ page, browser, baseURL }, testInfo) => {
  const office = await browser.newContext({ baseURL })
  try {
    await login(office.request, 'admin.demo')
    const board = await (await office.request.post('/api/boards', { headers, data: { name: 'OCR receipt project ' + testInfo.project.name } })).json()
    const worker = (await (await office.request.get('/api/workers')).json()).find(p => p.name === 'Demo field worker')
    await office.request.put('/api/boards/' + board.id + '/assignments', { headers, data: { user_ids: [worker.id] } })
    await login(page.request, 'worker.demo')
    await page.goto('/#/work/' + board.id)
    const box = page.getByRole('region', { name: 'Job receipts' })
    await box.getByRole('button', { name: 'Add receipt' }).click()
    await box.getByLabel('Take a receipt photo').setInputFiles({ name: 'IMG_2041.jpg', mimeType: 'image/jpeg', buffer: fs.readFileSync('../backend/tests/fixture_receipt.jpg') })
    await expect(box.getByText('Filled in from the photo. Check each field before saving.')).toBeVisible({ timeout: 30000 })
    await expect(box.getByLabel('Store or supplier')).toHaveValue('Home Depot')
    await expect(box.getByLabel('Receipt total ($)')).toHaveValue('54.41')
    await expect(box.getByLabel('Purchase date')).toHaveValue('2026-12-14')
    if (testInfo.project.name === 'mobile') await page.screenshot({ path: '../docs/screenshots/phone-8-receipt-ocr.png' })
    await box.getByRole('button', { name: 'Save receipt' }).click()
    await expect(page.getByText('Receipt saved to this job.')).toBeVisible()
    const ledger = await (await office.request.get('/api/work/' + board.id + '/receipts')).json()
    expect(ledger.items[0]).toMatchObject({ vendor: 'Home Depot', amount_cents: 5441, purchased_on: '2026-12-14' })
  } finally { await office.close() }
})
