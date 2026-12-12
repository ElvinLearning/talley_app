import { test, expect } from '@playwright/test'

const headers = { 'X-Talley-Request': '1' }
async function login(request, username) {
  const response = await request.post('/api/auth/login', { headers, data: { username, password: process.env.TALLEY_DEMO_PASSWORD } })
  expect(response.ok()).toBeTruthy()
}

test('client questionnaire creates a lead and offers the configured booking calendar', async ({ page, playwright, baseURL }) => {
  const office = await playwright.request.newContext({ baseURL, extraHTTPHeaders: headers })
  try {
    await login(office, 'admin.demo')
    const link = 'https://calendar.app.google/sample-fixture'
    expect((await office.put('/api/walkthroughs/settings', { data: { booking_url: link } })).ok()).toBeTruthy()
    await page.goto('/#/request-walkthrough')
    await page.getByLabel('Your name').fill('Test Walkthrough Client')
    await page.getByLabel('Email', { exact: true }).fill('walkthrough@example.test')
    await page.getByLabel('Property address and city').fill('100 Example Street, Philadelphia')
    await page.getByLabel('What kind of project is this?').selectOption('Kitchen')
    await page.getByLabel('What would you like us to look at?').fill('Replace the kitchen counters and sink.')
    await page.getByLabel('When would you like work to start?').selectOption('Within 3 months')
    await page.getByLabel('What budget are you considering?').selectOption('Still deciding')
    await page.getByRole('button', { name: 'Request walkthrough' }).click()
    await expect(page.getByRole('link', { name: 'Choose a walkthrough time' })).toHaveAttribute('href', link)
    const { requests } = await (await office.get('/api/walkthroughs')).json()
    const job = await (await office.get('/api/jobs/' + requests[0].id)).json()
    expect(job.customer.email).toBe('walkthrough@example.test')
    expect(job.scope).toContain('Within 3 months')
  } finally { await office.dispose() }
})

test('field receipt photo appears in the open office ledger', async ({ page, browser, baseURL }) => {
  const office = await browser.newContext({ baseURL })
  try {
    await login(office.request, 'admin.demo')
    const result = await office.request.post('/api/boards', { headers, data: { name: 'Sample receipt project' } })
    const board = await result.json()
    const people = await (await office.request.get('/api/workers')).json()
    const worker = people.find(person => person.name === 'Demo field worker')
    await office.request.put('/api/boards/' + board.id + '/assignments', { headers, data: { user_ids: [worker.id] } })
    const desk = await office.newPage()
    await desk.goto('/#/boards/' + board.id)
    await expect(desk.getByRole('region', { name: 'Job receipts' })).toContainText('$0.00')
    await login(page.request, 'worker.demo')
    await page.goto('/#/work/' + board.id)
    await page.getByRole('button', { name: 'Add receipt' }).click()
    const png = await page.evaluate(() => {
      const canvas = document.createElement('canvas')
      const context = canvas.getContext('2d')
      context.fillStyle = 'white'
      context.fillRect(0, 0, 300, 150)
      context.fillStyle = 'black'
      context.fillText('Sample supplier receipt', 12, 26)
      return canvas.toDataURL().split(',')[1]
    })
    await page.getByLabel('Choose receipt photo').setInputFiles({ name: 'receipt.png', mimeType: 'image/png', buffer: Buffer.from(png, 'base64') })
    await page.getByLabel('Store or supplier').fill('Fixture Supply')
    await page.getByLabel('Receipt total ($)').fill('28.35')
    await page.getByRole('button', { name: 'Save receipt' }).click()
    await expect(page.getByText('Receipt saved to this job.')).toBeVisible()
    await desk.bringToFront()
    const ledger = desk.getByRole('region', { name: 'Job receipts' })
    await expect(ledger).toContainText('$28.35', { timeout: 20000 })
    await expect(ledger.getByRole('link', { name: 'Fixture Supply' })).toBeVisible()
    const link = await ledger.getByRole('link', { name: 'Fixture Supply' }).getAttribute('href')
    expect((await office.request.get(link)).headers()['content-type']).toBe('image/jpeg')
    await expect(page.getByRole('button', { name: 'Adjust receipt' })).toHaveCount(0)
    await ledger.getByRole('button', { name: 'Adjust receipt' }).click()
    await ledger.getByLabel('Corrected amount after any returns ($)').fill('20.35')
    await ledger.getByLabel('Reason for adjustment').fill('Partial return')
    await ledger.getByRole('button', { name: 'Save adjustment' }).click()
    await expect(ledger).toContainText('$20.35')
    await expect(ledger).toContainText('Original: $28.35')
    await ledger.getByRole('button', { name: 'Adjust receipt' }).click()
    await expect(ledger.getByRole('list', { name: 'Adjustment history' })).toContainText('Partial return')
    expect((await office.request.get(link)).headers()['content-type']).toBe('image/jpeg')
  } finally { await office.close() }
})
