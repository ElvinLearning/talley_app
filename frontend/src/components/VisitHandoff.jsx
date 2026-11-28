import { useRef, useState } from 'react'
import { Alert, Field } from './ui'
import { send } from '../lib/api'
import { VISIT_EMAIL, dayLabel, easternDay, meetingStart, meetingTime, visitSummary } from '../lib/visitRequest'

export default function VisitHandoff({ details, config, onBack }) {
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(null)
  const [busy, setBusy] = useState(false)
  const [date, setDate] = useState('')
  const [time, setTime] = useState('')
  const key = useRef(null)
  async function submit(event) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const start = meetingStart(date, time)
      key.current ??= crypto.randomUUID()
      await send('/public/walkthrough', 'POST', { ...details, ...(config.demo ? config.sample : {}),
        visit_start: start, request_key: key.current })
      setSaved(new Date(start).getTime() / 1000)
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }
  if (saved) {
    const when = dayLabel(date) + ' at ' + meetingTime(saved) + ' Eastern'
    const email = 'mailto:' + VISIT_EMAIL + '?subject=' + encodeURIComponent('Walkthrough request · ' + details.project_type) +
      '&body=' + encodeURIComponent(visitSummary(details) + '\nRequested visit: ' + when)
    return <section className="card space-y-4 p-6 sm:p-8" aria-live="polite">
      <p className="eyebrow text-maroon">Talley calendar</p>
      <h1 className="page-title">Walkthrough requested</h1>
      <p className="font-semibold">{when}</p>
      <p className="text-steel">Your time is on the calendar for office review.</p>
      {config.demo && <><p className="text-sm text-steel">The shared demo uses sample contact details. For a real visit, send Anthony your details so he can follow up.</p><a className="btn-ghost" href={email}>Email project details</a></>}
    </section>
  }
  return <section className="card space-y-5 p-6 sm:p-8">
    <h1 className="page-title">Request a walkthrough time</h1>
    <p className="text-steel">Choose a time for a 30-minute visit to {details.address}. The office will review the request on the Talley calendar.</p>
    <form className="space-y-4" onSubmit={submit}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Preferred date" type="date" min={easternDay()} required value={date} onChange={e => setDate(e.target.value)} />
        <Field label="Start time (Eastern)" type="time" required value={time} onChange={e => setTime(e.target.value)} />
      </div>
      <Alert message={error} />
      <button disabled={busy} className="btn-primary">{busy ? 'Saving…' : 'Request this time'}</button>
    </form>
    <button type="button" disabled={busy} className="text-sm text-maroon underline" onClick={onBack}>Edit project details</button>
  </section>
}
