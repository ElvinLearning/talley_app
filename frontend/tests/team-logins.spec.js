// Office adds a crew member, and that person signs in with the temporary password.
import { test, expect } from '@playwright/test'

test('office adds a crew login that works on a phone', async ({ page, browser, baseURL }, testInfo) => {
  test.skip(testInfo.project.name !== 'mobile', 'one run is enough; checked at phone size')
  await page.goto('/')
  await page.getByLabel('Username', { exact: true }).fill('admin.demo')
  await page.getByLabel('Password', { exact: true }).fill(process.env.TALLEY_DEMO_PASSWORD)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Today', exact: true })).toBeVisible()
  await page.getByRole('link', { name: 'Crew', exact: true }).last().click()
  const box = page.getByRole('region', { name: 'Team logins' })
  await box.getByRole('button', { name: 'Add a person' }).click()
  const name = 'Test Crew ' + Date.now().toString().slice(-5)
  await box.getByLabel('Full name').fill(name)
  await box.getByRole('button', { name: 'Add person', exact: true }).click()
  await expect(box.getByText(name + ' is ready to sign in')).toBeVisible()
  const text = await box.getByRole('status').innerText()
  const username = text.match(/Username: (\S+)/)[1]
  const password = text.match(/Password: (\S+)/)[1]
  await page.screenshot({ path: '../docs/screenshots/phone-9-team-logins.png' })
  const crew = await browser.newPage({ baseURL })
  await crew.goto('/')
  await crew.getByLabel('Username', { exact: true }).fill(username)
  await crew.getByLabel('Password', { exact: true }).fill(password)
  await crew.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(crew.getByRole('button', { name: 'Sign out', exact: true })).toBeVisible()
  const me = await (await crew.request.get('/api/auth/me')).json()
  expect(me).toMatchObject({ username, role: 'worker', name })
  await crew.close()
})
