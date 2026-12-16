import { useEffect, useState } from 'react'
import { Copy, KeyRound, UserPlus } from 'lucide-react'
import { Alert, Field } from './ui'
import { request, send } from '../lib/api'

const ROLE = { admin: 'Office', worker: 'Field crew' }
const APP_URL = typeof window !== 'undefined' ? window.location.origin : ''

/** Office adds people and gets a username and temporary password to text them. */
export default function TeamLogins() {
  const [people, setPeople] = useState(null)
  const [blocked, setBlocked] = useState('')
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [shared, setShared] = useState(null)
  const [copied, setCopied] = useState(false)

  async function load() {
    try { setPeople(await request('/people')); setBlocked('') }
    catch (err) { setBlocked(err.status === 403 ? 'Sign in as the office to add logins for your team.' : err.message) }
  }
  useEffect(() => { load() }, [])

  const note = p => `Hi ${p.name.split(' ')[0]}, here's your login for the A E Talley app.\n${APP_URL}\nUsername: ${p.username}\nPassword: ${p.password}\nTip: open the link on your phone, then use "Add to Home Screen" so it's one tap away.`

  async function add(event) {
    event.preventDefault()
    if (busy) return
    const form = new FormData(event.currentTarget)
    setBusy(true); setError('')
    try {
      const person = await send('/people', 'POST', { name: form.get('name'), role: form.get('role'), phone: form.get('phone') || '' })
      setShared(person); setCopied(false); setOpen(false); load()
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }

  async function reset(person) {
    setBusy(true); setError('')
    try { setShared(await send(`/people/${person.id}/reset`, 'POST', {})); setCopied(false) }
    catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }

  async function copy() {
    try { await navigator.clipboard.writeText(note(shared)); setCopied(true) } catch { setCopied(false) }
  }

  return <section className="card mt-5 space-y-3 p-4 sm:p-5" aria-label="Team logins">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="section-title flex items-center gap-2"><KeyRound size={19} className="text-maroon" />Team logins</h2>
      {people && !open && <button className="btn-ghost" onClick={() => { setOpen(true); setShared(null) }}><UserPlus size={17} />Add a person</button>}
    </div>
    {blocked && <p className="text-sm text-steel">{blocked}</p>}
    {open && <form onSubmit={add} className="space-y-3 rounded-lg border border-line p-4">
      <Field label="Full name" name="name" required minLength={2} maxLength={80} placeholder="e.g. Howard Stockley" disabled={busy} />
      <Field label="What they do">
        <select className="field" name="role" defaultValue="worker" disabled={busy}>
          <option value="worker">Field crew: sees only the jobs you assign</option>
          <option value="admin">Office: sees everything, including prices</option>
        </select>
      </Field>
      <Field label="Phone (optional)" name="phone" type="tel" maxLength={30} disabled={busy} />
      <Alert message={error} />
      <div className="flex flex-wrap gap-2"><button className="btn-primary" disabled={busy}>{busy ? 'Adding…' : 'Add person'}</button><button type="button" className="btn-ghost" onClick={() => setOpen(false)} disabled={busy}>Cancel</button></div>
    </form>}
    {shared && <div className="space-y-2 rounded-lg bg-ok-tint p-4" role="status">
      <p className="font-semibold">{shared.name} is ready to sign in</p>
      <p className="tabular text-sm">Username: <b>{shared.username}</b><br />Password: <b>{shared.password}</b></p>
      <p className="text-xs text-steel">This password shows only once. Text it to them now. You can make a new one anytime.</p>
      <button className="btn-ghost" onClick={copy}><Copy size={16} />{copied ? 'Copied, paste it in a text' : 'Copy a text for them'}</button>
    </div>}
    {!open && error && <Alert message={error} />}
    {people && (people.length === 0 ? <p className="text-sm text-steel">No one added yet. Add yourself, Howard and the crew for the team test.</p> :
      <ul className="divide-y divide-line">{people.map(p => <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
        <div className="min-w-0"><p className="font-medium">{p.name}</p><p className="text-sm text-steel">{ROLE[p.role]} · {p.username}</p></div>
        <button className="btn-ghost" onClick={() => reset(p)} disabled={busy}>New password</button>
      </li>)}</ul>)}
  </section>
}
