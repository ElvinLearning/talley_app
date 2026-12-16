// The office adds a Magicplan and a HOVER PDF report to a job and sees the sizes.
import { test, expect } from '@playwright/test'
import fs from 'node:fs'

const headers = { 'X-Talley-Request': '1' }

test('measurement reports show room and roof sizes on the job', async ({ page }, testInfo) => {
  const login = await page.request.post('/api/auth/login', { headers, data: { username: 'admin.demo', password: process.env.TALLEY_DEMO_PASSWORD } })
  expect(login.ok()).toBeTruthy()
  const customer = await (await page.request.post('/api/customers', { headers, data: { name: 'Scan Customer ' + testInfo.project.name, contact: 'Test', email: 'scan@example.test', phone: '215-555-0102' } })).json()
  const job = await (await page.request.post('/api/jobs', { headers, data: { customer_id: customer.id, name: 'Rear wall repair', address: '1 Example St', scope: 'Synthetic scan test' } })).json()
  await page.goto('/#/jobs/' + job.id)
  const box = page.getByRole('region', { name: 'Measurements' })
  await expect(box.getByText('No reports yet.', { exact: false })).toBeVisible()

  await box.getByLabel('Measurement report PDF').setInputFiles({ name: 'Sample Report.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync('../backend/tests/fixtures/magicplan_sample.pdf') })
  const rooms = box.getByRole('table', { name: 'Rooms on 1st Floor' })
  await expect(rooms).toBeVisible({ timeout: 20000 })
  await expect(rooms.getByRole('row', { name: /Kitchen/ })).toContainText('456')
  await expect(box.getByText('Leak at rear wall, check subfloor')).toBeVisible()
  await expect(box.getByRole('table', { name: 'Rooms on Basement • Level 1' })).toContainText('no height')

  await box.getByLabel('Measurement report PDF').setInputFiles({ name: 'Hover Sample.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync('../backend/tests/fixtures/hover_sample.pdf') })
  const roof = box.getByRole('table', { name: 'Roof', exact: true })
  await expect(roof).toBeVisible({ timeout: 20000 })
  await expect(roof.getByRole('row', { name: /\+10%/ })).toContainText('1,320')
  await expect(box.getByText('6/12')).toBeVisible()
  if (testInfo.project.name === 'mobile') await page.screenshot({ path: '../docs/screenshots/phone-9-measurements.png', fullPage: true })

  await box.getByLabel('Measurement report PDF').setInputFiles({ name: 'notes.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF') })
  await expect(box.getByRole('alert')).toBeVisible({ timeout: 20000 })
})
