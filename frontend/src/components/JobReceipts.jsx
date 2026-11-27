import { useEffect, useRef, useState } from 'react'
import { Camera, ReceiptText } from 'lucide-react'
import { Alert, Field } from './ui'
import { API_BASE, request, send } from '../lib/api'
import { dollars, shortDate } from '../lib/format'

const localDate = () => {
  const today = new Date()
  return new Date(today.getTime() - today.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
}

async function preparePhoto(file) {
  if (!file?.size) throw new Error('Choose a receipt photo.')
  if (file.size > 35 * 1024 * 1024) throw new Error('Choose a photo smaller than 35 MB.')
  const url = URL.createObjectURL(file)
  try {
    const image = new Image()
    image.src = url
    await image.decode()
    const scale = Math.min(1, 2400 / Math.max(image.naturalWidth, image.naturalHeight))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(image.naturalWidth * scale))
    canvas.height = Math.max(1, Math.round(image.naturalHeight * scale))
    const context = canvas.getContext('2d')
    context.fillStyle = 'white'
    context.fillRect(0, 0, canvas.width, canvas.height)
    context.drawImage(image, 0, 0, canvas.width, canvas.height)
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.88))
    if (!blob) throw new Error()
    return blob
  } catch { throw new Error('This photo could not be opened. Choose a JPEG or PNG, or take a new photo.') }
  finally { URL.revokeObjectURL(url) }
}

export default function JobReceipts({ boardId, budgetCents, worker = false, preview = false }) {
  const [ledger, setLedger] = useState(null)
  const [formOpen, setFormOpen] = useState(false)
  const [file, setFile] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [listError, setListError] = useState('')
  const [notice, setNotice] = useState('')
  const [generation, setGeneration] = useState(0)
  const key = useRef(null)
  const path = '/work/' + boardId + '/receipts'
  useEffect(() => {
    if (preview) return
    let active = true
    let loading = false
    async function refresh() {
      if (loading || document.hidden) return
      loading = true
      try {
        const rows = await request(path)
        if (active) { setLedger(rows); setListError('') }
      } catch (err) { if (active) setListError(err.message) }
      finally { loading = false }
    }
    refresh()
    const interval = window.setInterval(refresh, 10000)
    document.addEventListener('visibilitychange', refresh)
    return () => { active = false; clearInterval(interval); document.removeEventListener('visibilitychange', refresh) }
  }, [path, generation, preview])

  async function submit(event) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    setNotice('')
    key.current ??= crypto.randomUUID()
    try {
      if (ledger.sample_only) {
        await send(path + '/sample', 'POST', { request_key: key.current })
      } else {
        const body = new FormData(event.currentTarget)
        body.set('amount_cents', String(Math.round(Number(body.get('total')) * 100)))
        body.delete('total')
        body.set('request_key', key.current)
        body.set('photo', await preparePhoto(file), 'receipt.jpg')
        await request(path, { method: 'POST', headers: { 'X-Talley-Request': '1' }, body })
      }
      setNotice(ledger.sample_only ? 'Sample receipt is on this job.' : 'Receipt saved to this job.')
      setFormOpen(false)
      setFile(null)
      key.current = null
      setGeneration(v => v + 1)
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }

  return <section className="card space-y-3 p-4 sm:p-5" aria-label="Job receipts">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="section-title flex items-center gap-2"><ReceiptText size={19} className="text-maroon" />{worker ? 'My job receipts' : 'Job receipts'}</h2>
      {!formOpen && <button className="btn-ghost" disabled={preview || !ledger} onClick={() => { setFormOpen(true); setNotice(''); setError('') }}><Camera size={17} />Add receipt</button>}
    </div>
    {preview ? <p className="text-sm text-steel">Assigned crew can photograph a receipt here, enter the store and total, and save it to this job.</p> : <>
      {!ledger && !listError && <p className="text-steel">Loading receipts…</p>}
      <Alert message={listError}>{listError && <button className="btn-ghost" onClick={() => setGeneration(v => v + 1)}>Retry</button>}</Alert>
      {ledger && <>
        {!worker && <div className="flex flex-wrap justify-between gap-3 rounded-lg bg-paper p-3">
          <div><p className="text-sm text-steel">Receipt spend</p><p className="tabular text-xl font-semibold">{dollars(ledger.total_cents)}</p></div>
          {budgetCents != null && <div><p className="text-sm text-steel">Cost budget</p><p className="tabular text-xl font-semibold">{dollars(budgetCents)}</p></div>}
        </div>}
        {formOpen && <form onSubmit={submit} className="space-y-4 rounded-lg border border-line p-4">
          {ledger.sample_only ? <p className="text-sm text-steel">Try the sample materials receipt for $48.72. Sign in to upload a photo from your phone.</p> : <>
            <div className="flex flex-wrap gap-2">
              <label className="btn-ghost relative cursor-pointer"><Camera size={17} />Take photo<input aria-label="Take a receipt photo" className="absolute inset-0 w-full cursor-pointer opacity-0" type="file" accept="image/*" capture="environment" onChange={e => { if (e.target.files[0]) setFile(e.target.files[0]) }} disabled={busy} /></label>
              <label className="btn-ghost relative cursor-pointer">Choose photo<input aria-label="Choose receipt photo" className="absolute inset-0 w-full cursor-pointer opacity-0" type="file" accept="image/*" onChange={e => { if (e.target.files[0]) setFile(e.target.files[0]) }} disabled={busy} /></label>
            </div>
            {file && <p className="break-words text-sm text-steel">{file.name}</p>}
            <Field label="Store or supplier" name="vendor" required maxLength={120} placeholder="e.g. Home Depot" disabled={busy} />
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Receipt total ($)" name="total" required type="number" min="0.01" max="1000000" step="0.01" inputMode="decimal" placeholder="0.00" disabled={busy} />
              <Field label="Purchase date" name="purchased_on" required type="date" defaultValue={localDate()} disabled={busy} />
            </div>
          </>}
          <Alert message={error} />
          <div className="flex flex-wrap gap-2"><button className="btn-primary" disabled={busy}>{busy ? 'Saving…' : ledger.sample_only ? 'Save sample receipt' : 'Save receipt'}</button><button className="btn-ghost" type="button" disabled={busy} onClick={() => { setFormOpen(false); setFile(null); key.current = null }}>Cancel</button></div>
        </form>}
        <Alert tone="ok" message={notice} />
        {ledger.count === 0 ? <p className="text-sm text-steel">No receipts submitted yet.</p> :
          <><p className="text-sm text-steel">{ledger.count > ledger.items.length ? 'Showing the latest ' + ledger.items.length + ' of ' : ''}{ledger.count} receipt{ledger.count === 1 ? '' : 's'}</p>
          <ul className="divide-y divide-line">{ledger.items.map(item => <li key={item.id} className="flex justify-between gap-3 py-2">
            <div className="min-w-0"><a className="break-words font-semibold text-maroon underline" href={API_BASE + path + '/' + item.id + '/photo'} target="_blank" rel="noreferrer">{item.vendor}</a><p className="text-sm text-steel">{shortDate(item.purchased_on)} · {item.submitted_by}</p></div>
            <span className="tabular font-semibold">{dollars(item.amount_cents)}</span></li>)}</ul></>}
      </>}
    </>}
  </section>
}
