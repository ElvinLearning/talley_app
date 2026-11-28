import { test, expect } from '@playwright/test'
import { easternDay, dayLabel } from '../src/lib/visitRequest.js'

test('office meeting persists on Today and a website request can be confirmed on Calendar', async ({ page, browser, baseURL }, info) => {
  const date = easternDay(new Date(Date.now() + (info.project.name === 'mobile' ? 5 : 3) * 86400000))
  const title = 'Sample planning meeting ' + info.project.name
  await page.request.post('/api/auth/login', {
    headers: { 'X-Talley-Request': '1' }, data: { username: 'admin.demo', password: process.env.TALLEY_DEMO_PASSWORD },
  })
  await page.goto('/#/today')
  await page.getByRole('link', { name: 'Open calendar' }).click()
  await page.getByRole('button', { name: 'Add meeting' }).click()
  await page.getByLabel('Meeting title').fill(title)
  await page.getByLabel('Meeting date').fill(date)
  await page.getByLabel('Start time (Eastern)').fill('09:30')
  await page.getByRole('button', { name: 'Save meeting' }).click()
  await expect(page.getByRole('region', { name: 'Day agenda' }).getByRole('heading', {name:title})).toBeVisible()
  await page.goto('/#/today')
  await expect(page.getByRole('link', { name: new RegExp(title) })).toBeVisible()
  const visitor = await browser.newContext({ baseURL })
  try {
    const form = await visitor.newPage()
    await form.goto('/#/property-visit')
    await form.getByLabel('Your name').fill('Calendar Demo')
    await form.getByLabel('Email', { exact: true }).fill('example@example.test')
    await form.getByLabel('Property address and city').fill('10 Example Street, Philadelphia')
    await form.getByLabel('What kind of project is this?').selectOption('Kitchen')
    await form.getByLabel('What would you like us to look at?').fill('Review a sample kitchen.')
    await form.getByLabel('When would you like work to start?').selectOption('Planning ahead')
    await form.getByLabel('What budget are you considering?').selectOption('Still deciding')
    await form.getByRole('button', { name: 'Choose a visit time' }).click()
    await form.getByLabel('Preferred date').fill(date)
    await form.getByLabel('Start time (Eastern)').fill('09:30')
    await form.getByRole('button', { name: 'Request this time' }).click()
    await expect(form.getByRole('alert')).toContainText('overlaps')
    await form.getByLabel('Start time (Eastern)').fill('11:30')
    await form.getByRole('button', { name: 'Request this time' }).click()
    await expect(form.getByRole('heading', { name: 'Walkthrough requested' })).toBeVisible()
    await page.goto('/#/calendar/' + date)
    const agenda = page.getByRole('region', { name: 'Day agenda' })
    await expect(agenda.getByText('Requested', { exact: true })).toBeVisible()
    await agenda.getByRole('button', { name: 'Confirm time' }).click()
    await expect(agenda.getByText('Scheduled', { exact: true })).toHaveCount(2)
    await page.reload()
    await expect(agenda.getByText('Scheduled', { exact: true })).toHaveCount(2)
    await expect(agenda.getByRole('heading', { name: dayLabel(date) })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
  } finally { await visitor.close() }
})
