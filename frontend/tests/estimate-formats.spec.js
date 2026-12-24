import {test, expect} from '@playwright/test'
test('new formats save, reload and print with matching totals', async ({page}) => {
  await page.goto('/')
  await page.getByLabel('Username',{exact:true}).fill('admin.demo')
  await page.getByLabel('Password',{exact:true}).fill(process.env.TALLEY_DEMO_PASSWORD)
  await page.getByRole('button',{name:'Sign in',exact:true}).click()
  await expect(page.getByRole('heading',{name:'Today',exact:true})).toBeVisible()
  const headers={'X-Talley-Request':'1'}
  for(const fmt of ['standard','restoration','trade']){
    const c=await page.request.post('/api/customers',{headers,data:{name:'Synthetic format QA',contact:'Test Person',email:'test@example.test',phone:'555-0100'}})
    expect(c.ok()).toBeTruthy()
    const j=await page.request.post('/api/jobs',{headers,data:{customer_id:(await c.json()).id,name:'Synthetic '+fmt,address:'Example only',scope:'Demo work'}})
    expect(j.ok()).toBeTruthy()
    const job=await j.json()
    const e=await page.request.post('/api/jobs/'+job.id+'/estimates',{headers})
    expect(e.ok()).toBeTruthy()
    const id=(await e.json()).id
    await page.goto('/#/jobs/'+job.id+'/estimates/'+id)
    await page.getByLabel('Estimate format',{exact:true}).selectOption(fmt)
    await page.getByLabel('Description',{exact:true}).fill('Synthetic material')
    if(fmt==='restoration'){
      await page.getByLabel('Unit cost',{exact:true}).fill('75')
      await page.getByLabel('Replace rate / unit',{exact:true}).fill('80')
      await page.getByLabel('Remove rate / unit',{exact:true}).fill('20')
      await page.getByLabel('Tax ($ / line)',{exact:true}).fill('6')
      await page.getByLabel('O&P ($ / line)',{exact:true}).fill('20')
    } else{
      await page.getByLabel('Unit cost',{exact:true}).fill('100')
      if(fmt==='standard') await page.getByLabel('Customer selling rate / unit',{exact:true}).fill('120')
      else await page.getByLabel('Markup on cost (%)',{exact:true}).fill('20')
      if(fmt==='trade') await page.getByLabel('Allowances, exclusions & client notes',{exact:true}).fill('Fixtures supplied by owner.')
    }
    const expected=fmt==='restoration'?'$126.00':'$120.00'
    await expect(page.getByTestId('client-total')).toHaveText(expected)
    await page.getByRole('button',{name:'Save estimate',exact:true}).filter({visible:true}).first().click()
    await expect(page.getByTestId('save-state')).toContainText('Saved')
    await page.reload()
    await expect(page.getByLabel('Estimate format',{exact:true})).toHaveValue(fmt)
    await expect(page.getByTestId('client-total')).toHaveText(expected)
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy()
    await page.getByRole('button',{name:'Client preview',exact:true}).click()
    await expect(page.getByTestId('proposal-total')).toHaveText(expected)
    if(fmt==='standard') await expect(page.getByText(/Selling rate:/)).toBeVisible()
    if(fmt==='restoration') await expect(page.getByText(/Remove \$20.00/)).toBeVisible()
    if(fmt==='trade') await expect(page.getByText('Fixtures supplied by owner.')).toBeVisible()
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy()
    const pdf=await page.pdf({format:"Letter"})
    expect(pdf.subarray(0,4).toString()).toBe("%PDF")
  }
})
