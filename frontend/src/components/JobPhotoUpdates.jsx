import { useEffect, useRef, useState } from 'react'
import { Camera, Images } from 'lucide-react'
import { Alert, Field } from './ui'
import { API_BASE, request } from '../lib/api'
import { stampLabel } from '../lib/format'
import { preparePhoto } from '../lib/photo'

/** Progress photos with a short note. Crew add them from the job; the office reviews them by job. */
export default function JobPhotoUpdates({ boardId, worker = false, preview = false }) {
  const [list, setList] = useState(null)
  const [formOpen, setFormOpen] = useState(false)
  const [file, setFile] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [listError, setListError] = useState('')
  const [notice, setNotice] = useState('')
  const [generation, setGeneration] = useState(0)
  const key = useRef(null)
  const path = '/work/' + boardId + '/updates'

  useEffect(() => {
    if (preview) return
    let active = true
    let loading = false
    async function refresh() {
      if (loading || document.hidden) return
      loading = true
      try {
        const rows = await request(path)
        if (active) { setList(rows); setListError('') }
      } catch (err) { if (active) setListError(err.message) }
      finally { loading = false }
    }
    refresh()
    const interval = window.setInterval(refresh, 15000)
    document.addEventListener('visibilitychange', refresh)
    return () => { active = false; clearInterval(interval); document.removeEventListener('visibilitychange', refresh) }
  }, [path, generation, preview])

  function close() { setFormOpen(false); setFile(null); key.current = null }

  async function submit(event) {
    event.preventDefault()
    if (busy) return
    if (!file) { setError('Take or choose a photo first.'); return }
    setBusy(true)
    setError('')
    setNotice('')
    key.current ??= crypto.randomUUID()
    try {
      const body = new FormData(event.currentTarget)
      body.set('request_key', key.current)
      body.set('photo', await preparePhoto(file, 'progress photo'), 'update.jpg')
      await request(path, { method: 'POST', headers: { 'X-Talley-Request': '1' }, body })
      setNotice('Photo update saved to this job.')
      close()
      setGeneration(v => v + 1)
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }

  const pick = e => { if (e.target.files[0]) setFile(e.target.files[0]) }

  return <section className="card space-y-3 p-4 sm:p-5" aria-label="Photo updates">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="section-title flex items-center gap-2"><Images size={19} className="text-maroon" />{worker ? 'My photo updates' : 'Photo updates from the field'}</h2>
      {worker && !formOpen && <button className="btn-ghost" disabled={preview || !list || !list.can_add} onClick={() => { setFormOpen(true); setNotice(''); setError('') }}><Camera size={17} />Add photo update</button>}
    </div>
    {preview ? <p className="text-sm text-steel">Assigned crew can take a progress photo here, add a short note, and send it to the office under this job.</p> : <>
      {!list && !listError && <p className="text-steel">Loading photo updates…</p>}
      <Alert message={listError}>{listError && <button className="btn-ghost" onClick={() => setGeneration(v => v + 1)}>Retry</button>}</Alert>
      {list && <>
        {worker && !list.can_add && <p className="text-sm text-steel">Sign in as a field worker to send photo updates.</p>}
        {formOpen && <form onSubmit={submit} className="space-y-4 rounded-lg border border-line p-4">
          <div className="flex flex-wrap gap-2">
            <label className="btn-ghost relative cursor-pointer"><Camera size={17} />Take photo<input aria-label="Take a progress photo" className="absolute inset-0 w-full cursor-pointer opacity-0" type="file" accept="image/*" capture="environment" onChange={pick} disabled={busy} /></label>
            <label className="btn-ghost relative cursor-pointer">Choose photo<input aria-label="Choose progress photo" className="absolute inset-0 w-full cursor-pointer opacity-0" type="file" accept="image/*" onChange={pick} disabled={busy} /></label>
          </div>
          {file && <p className="break-words text-sm text-steel">{file.name}</p>}
          <Field label="What does this show?" hint="280 characters or less">
            <textarea className="field" name="description" required maxLength={280} rows={3} disabled={busy}
              placeholder="e.g. Drywall hung in the back bedroom, ready for tape" />
          </Field>
          <Alert message={error} />
          <div className="flex flex-wrap gap-2"><button className="btn-primary" disabled={busy}>{busy ? 'Sending…' : 'Send photo update'}</button><button className="btn-ghost" type="button" disabled={busy} onClick={close}>Cancel</button></div>
        </form>}
        <Alert tone="ok" message={notice} />
        {list.count === 0 ? <p className="text-sm text-steel">No photo updates yet.</p> :
          <><p className="text-sm text-steel">{list.count > list.items.length ? 'Showing the latest ' + list.items.length + ' of ' : ''}{list.count} photo update{list.count === 1 ? '' : 's'}</p>
          <ul className="grid gap-3 sm:grid-cols-2">{list.items.map(item => {
            const src = API_BASE + path + '/' + item.id + '/photo'
            return <li key={item.id} className="overflow-hidden rounded-lg border border-line">
              <a href={src} target="_blank" rel="noreferrer"><img src={src} alt={item.description} loading="lazy" className="h-44 w-full bg-paper object-cover" /></a>
              <div className="p-3">
                <p className="break-words">{item.description}</p>
                <p className="mt-1 text-sm text-steel">{stampLabel(item.created_at)} · {item.submitted_by}</p>
              </div>
            </li>
          })}</ul></>}
      </>}
    </>}
  </section>
}
