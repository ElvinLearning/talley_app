import { useState } from 'react'
import { Alert, Field } from './ui'
import { VISIT_EMAIL, visitCalendarUrl, visitSummary } from '../lib/visitRequest'

export default function VisitHandoff({ details, recorded, onBack }) {
  const [error, setError] = useState('')
  const [draft, setDraft] = useState('')
  const [date, setDate] = useState('')
  const [time, setTime] = useState('')
  const summary = visitSummary(details)
  const email = 'mailto:' + VISIT_EMAIL + '?subject=' + encodeURIComponent('Property walkthrough request · ' + details.project_type) +
    '&body=' + encodeURIComponent(summary + (date && time ? '\nPreferred visit: ' + date + ' at ' + time + ' Eastern time' : '') + '\n\nPlease contact me to confirm a visit.')
  function prepare(event) {
    event.preventDefault()
    try { setDraft(visitCalendarUrl(details, date, time)); setError('') }
    catch (err) { setError(err.message); setDraft('') }
  }
  return <section className="card space-y-5 p-6 sm:p-8">
    <h1 className="page-title">Propose a walkthrough time</h1>
    <p className="text-steel">{recorded ? 'The office has received your project details. ' : ''}Choose a time to propose to Anthony for a 30-minute visit to {details.address}. He’ll confirm availability with you.</p>
    <form className="space-y-4" onSubmit={prepare}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Preferred date" type="date" required value={date} onChange={e => { setDate(e.target.value); setDraft(''); setError('') }} />
        <Field label="Start time (Eastern)" type="time" required value={time} onChange={e => { setTime(e.target.value); setDraft(''); setError('') }} />
      </div>
      <Alert message={error} />
      {draft ? <div className="rounded-lg bg-paper p-4 space-y-3">
        <p>In Google Calendar, save the event and send the invitation to {VISIT_EMAIL}. Your project details will appear in the invitation.</p>
        <a className="btn-primary" href={draft} target="_blank" rel="noreferrer">Open Google Calendar draft</a>
      </div> : <button className="btn-primary">Prepare calendar invitation</button>}
    </form>
    <div className="border-t border-line pt-4">
      <p className="text-sm text-steel">Prefer email? Send your project details to Anthony and he’ll arrange a time.</p>
      <a className="btn-ghost mt-2" href={email}>Open email draft</a>
    </div>
    {onBack && <button type="button" className="text-sm text-maroon underline" onClick={onBack}>Edit project details</button>}
  </section>
}
