import { useEffect, useRef, useState } from 'react'
import { Camera, Loader2, ReceiptText } from 'lucide-react'
import { Alert, Field } from './ui'
import { API_BASE, request, send } from '../lib/api'
import { dollars, shortDate } from '../lib/format'
import { preparePhoto } from '../lib/photo'

const localDate = () => {
  const today = new Date()
  return new Date(today.getTime() - today.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
}

function ReceiptAdjustment({ item, path, onSaved }) {
  const [open, setOpen] = useState(false)
  const [history, setHistory] = useState([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const requestState = useRef(null)
  const url = path + '/' + item.id + '/adjustments'

  async function toggle() {
    setError('')
    setOpen(!open)
    if (!open) {
      setHistory([])
      try { setHistory(await request(url)) }
      catch (err) { setError(err.message) }
    }
  }

  async function save(event) {
    event.preventDefault()
    if (busy) return
    const form = new FormData(event.currentTarget)
    const amount_cents = Math.round(Number(form.get('amount')) * 100)
    const reason = String(form.get('reason')).trim()
    if (!reason) { setError('Enter a reason for the change.'); return }
    const input = { expected_cents: item.amount_cents, amount_cents, reason }
    const signature = JSON.stringify(input)
    if (requestState.current?.signature !== signature) requestState.current = { signature, key: crypto.randomUUID() }
    setBusy(true)
    setError('')
    try {
      await send(url, 'POST', { ...input, request_key: requestState.current.key })
      setOpen(false)
      requestState.current = null
      onSaved()
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }

  return <div className="mt-2">
    <button className="btn-ghost" type="button" aria-expanded={open} onClick={toggle} disabled={busy}>Adjust receipt</button>
    {open && <form className="space-y-2" onSubmit={save}>
      <Field key={item.amount_cents} label="Corrected amount after any returns ($)" name="amount" type="number"
        inputMode="decimal" min="0" max="1000000" step="0.01" defaultValue={(item.amount_cents / 100).toFixed(2)} required disabled={busy} />
      <p className="text-xs text-steel">Enter 0 for a full return or void. The original photo and total stay on file.</p>
      <Field label="Reason for adjustment" name="reason" maxLength={500} required disabled={busy} />
      <Alert message={error} />
      <button className="btn-primary" disabled={busy}>{busy ? 'Saving…' : 'Save adjustment'}</button>
      {history.length > 0 && <ul aria-label="Adjustment history" className="text-sm text-steel">
        {history.map((row, i) => <li key={i}>{dollars(row.previous_cents)} → {dollars(row.adjusted_cents)} · {row.changed_by} · {shortDate(row.created_at)} · {row.reason}</li>)}
      </ul>}
    </form>}
  </div>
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
  const formRef = useRef(null)
  const touched = useRef(new Set())
  const scanId = useRef(0)
  const [scan, setScan] = useState('')
  const [prepared, setPrepared] = useState(null)
  const [photoUrl, setPhotoUrl] = useState('')
  useEffect(() => () => { if (photoUrl) URL.revokeObjectURL(photoUrl) }, [photoUrl])
  const path = '/work/' + boardId + '/receipts'

  function closeForm() {
    setFormOpen(false); setFile(null); setPrepared(null); setScan(''); setPhotoUrl(''); key.current = null
    touched.current = new Set(); scanId.current += 1
  }

  async function choose(chosen) {
    if (!chosen) return
    setFile(chosen)
    setPhotoUrl(URL.createObjectURL(chosen))
    setError('')
    const run = ++scanId.current
    setScan('reading')
    try {
      const photo = await preparePhoto(chosen, 'receipt photo')
      if (run !== scanId.current) return
      setPrepared(photo)
      const body = new FormData()
      body.set('photo', photo, 'receipt.jpg')
      const found = await request(path + '/scan', { method: 'POST', headers: { 'X-Talley-Request': '1' }, body })
      if (run !== scanId.current || !formRef.current) return
      const fields = formRef.current.elements
      const fill = (name, value) => { if (value != null && value !== '' && !touched.current.has(name)) fields[name].value = value }
      fill('vendor', found.vendor)
      fill('total', found.amount_cents ? (found.amount_cents / 100).toFixed(2) : null)
      fill('purchased_on', found.purchased_on)
      setScan(found.vendor || found.amount_cents || found.purchased_on ? 'filled' : 'empty')
    } catch (err) {
      if (run === scanId.current) setScan(err.status === 503 ? '' : 'empty')
    }
  }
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
      if (event.nativeEvent?.submitter?.name === 'sample') {
        await send(path + '/sample', 'POST', { request_key: key.current })
      } else {
        if (!file) throw new Error('Snap a photo of the receipt first.')
        const body = new FormData(event.currentTarget)
        body.set('amount_cents', String(Math.round(Number(body.get('total')) * 100)))
        body.delete('total')
        body.set('request_key', key.current)
        body.set('photo', prepared || await preparePhoto(file, 'receipt photo'), 'receipt.jpg')
        await request(path, { method: 'POST', headers: { 'X-Talley-Request': '1' }, body })
      }
      setNotice('Receipt saved to this job.')
      closeForm()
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
        {formOpen && <form ref={formRef} onSubmit={submit} className="space-y-4 rounded-lg border border-line p-4"
          onInput={e => { if (e.target.name) touched.current.add(e.target.name) }}>
          {ledger.sample_only && <p className="text-sm text-steel">Heads up: this is the shared demo, so anyone with the link can see photos saved here. Use a test receipt.</p>}
          <div className="flex flex-wrap gap-2">
            <label className="btn-ghost relative cursor-pointer"><Camera size={17} />Take photo<input aria-label="Take a receipt photo" className="absolute inset-0 w-full cursor-pointer opacity-0" type="file" accept="image/*" capture="environment" onChange={e => choose(e.target.files[0])} disabled={busy} /></label>
            <label className="btn-ghost relative cursor-pointer">Choose photo<input aria-label="Choose receipt photo" className="absolute inset-0 w-full cursor-pointer opacity-0" type="file" accept="image/*" onChange={e => choose(e.target.files[0])} disabled={busy} /></label>
          </div>
          {photoUrl && <img src={photoUrl} alt="Your receipt photo" className="max-h-56 w-auto rounded-lg border border-line" />}
          {scan === 'reading' && <p className="flex items-center gap-2 text-sm text-steel" role="status"><Loader2 size={16} className="animate-spin" />Just a sec, reading your receipt…</p>}
          {scan === 'filled' && <p className="text-sm text-ok" role="status">Got it! Give these a quick look before you save.</p>}
          {scan === 'empty' && <p className="text-sm text-steel" role="status">Couldn't make that one out. Just type the details below.</p>}
          <Field label="Store or supplier" name="vendor" required maxLength={120} placeholder="e.g. Home Depot" disabled={busy} />
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Receipt total ($)" name="total" required type="number" min="0.01" max="1000000" step="0.01" inputMode="decimal" placeholder="0.00" disabled={busy} />
            <Field label="Purchase date" name="purchased_on" required type="date" defaultValue={localDate()} disabled={busy} />
          </div>
          <Alert message={error} />
          <div className="flex flex-wrap gap-2">
            <button className="btn-primary" disabled={busy || scan === 'reading'}>{busy ? 'Saving…' : scan === 'reading' ? 'One sec…' : 'Save receipt'}</button>
            <button className="btn-ghost" type="button" disabled={busy} onClick={closeForm}>Cancel</button>
            {ledger.sample_only && <button className="btn-ghost" name="sample" formNoValidate disabled={busy}>Use sample receipt</button>}
          </div>
        </form>}
        <Alert tone="ok" message={notice} />
        {ledger.count === 0 ? <p className="text-sm text-steel">No receipts submitted yet.</p> :
          <><p className="text-sm text-steel">{ledger.count > ledger.items.length ? 'Showing the latest ' + ledger.items.length + ' of ' : ''}{ledger.count} receipt{ledger.count === 1 ? '' : 's'}</p>
          <ul className="divide-y divide-line">{ledger.items.map(item => <li key={item.id} className="flex justify-between gap-3 py-2">
            <div className="min-w-0"><a className="break-words font-semibold text-maroon underline" href={API_BASE + path + '/' + item.id + '/photo'} target="_blank" rel="noreferrer">{item.vendor}</a><p className="text-sm text-steel">{shortDate(item.purchased_on)} · {item.submitted_by}</p>
              {item.sample ? <p className="text-xs text-steel">{ledger.sample_only ? 'Demo sample' : 'Demo sample · excluded from spend'}</p> :
                item.original_cents !== item.amount_cents && <p className="text-xs text-steel">Original: {dollars(item.original_cents)}</p>}
              {ledger.can_adjust && !worker && !item.sample && <ReceiptAdjustment item={item} path={path} onSaved={() => {
                setNotice('Receipt adjustment saved.')
                setGeneration(v => v + 1)
              }} />}
            </div>
            <span className="tabular font-semibold">{dollars(item.amount_cents)}</span></li>)}</ul></>}
      </>}
    </>}
  </section>
}
