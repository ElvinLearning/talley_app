// Agreement 6.3 (b) and (c): an assigned worker sends a photo with a description from
// the phone, and the office sees it under the correct job.
import { test, expect } from '@playwright/test'

const headers = { 'X-Talley-Request': '1' }
async function login(request, username) {
  const response = await request.post('/api/auth/login', { headers, data: { username, password: process.env.TALLEY_DEMO_PASSWORD } })
  expect(response.ok()).toBeTruthy()
}

test('worker photo update appears under the correct job for the office', async ({ page, browser, baseURL }, testInfo) => {
  const office = await browser.newContext({ baseURL, viewport: { width: 1440, height: 1000 } })
  try {
    await login(office.request, 'admin.demo')
    const make = async name => (await (await office.request.post('/api/boards', { headers, data: { name } })).json()).id
    const board = await make('Photo update project ' + testInfo.project.name)
    const elsewhere = await make('Other project ' + testInfo.project.name)
    const people = await (await office.request.get('/api/workers')).json()
    const worker = people.find(person => person.name === 'Demo field worker')
    await office.request.put('/api/boards/' + board + '/assignments', { headers, data: { user_ids: [worker.id] } })
    await login(page.request, 'worker.demo')
    await page.goto('/#/work/' + board)
    const mine = page.getByRole('region', { name: 'Photo updates' })
    await expect(mine).toContainText('No photo updates yet.')
    await mine.getByRole('button', { name: 'Add photo update' }).click()
    const png = await page.evaluate(() => {
      const canvas = document.createElement('canvas')
      canvas.width = 640; canvas.height = 420
      const c = canvas.getContext('2d')
      c.fillStyle = '#c9b79c'; c.fillRect(0, 0, 640, 420)
      c.fillStyle = '#7a5c3a'; c.fillRect(60, 120, 520, 200)
      c.fillStyle = 'black'; c.font = '28px sans-serif'; c.fillText('Sample site photo', 40, 60)
      return canvas.toDataURL().split(',')[1]
    })
    await mine.getByLabel('Choose progress photo').setInputFiles({ name: 'site.png', mimeType: 'image/png', buffer: Buffer.from(png, 'base64') })
    await mine.getByLabel('What does this show?').fill('Base cabinets set and leveled')
    await mine.getByRole('button', { name: 'Send photo update' }).click()
    await expect(page.getByText('Photo update saved to this job.')).toBeVisible()
    await expect(mine.getByRole('img', { name: 'Base cabinets set and leveled' })).toBeVisible()
    if (testInfo.project.name === 'mobile') await page.screenshot({ path: '../docs/screenshots/phone-7-photo-update.png', fullPage: false })
    const desk = await office.newPage()
    await desk.goto('/#/boards/' + board)
    const updates = desk.getByRole('region', { name: 'Photo updates' })
    await expect(updates).toContainText('Base cabinets set and leveled')
    await expect(updates).toContainText('Demo field worker')
    await updates.scrollIntoViewIfNeeded()
    if (testInfo.project.name === 'desktop') await updates.screenshot({ path: '../docs/screenshots/desktop-8-photo-updates.png' })
    await desk.goto('/#/boards/' + elsewhere)
    await expect(desk.getByRole('region', { name: 'Photo updates' })).toContainText('No photo updates yet.')
  } finally { await office.close() }
})
