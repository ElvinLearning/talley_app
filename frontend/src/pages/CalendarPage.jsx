import { useEffect, useRef, useState } from 'react'
import { CalendarDays, ChevronLeft, ChevronRight, Clock3, MapPin, Plus } from 'lucide-react'
import Sheet from '../components/Sheet'
import { Alert, Field } from '../components/ui'
import { request, send } from '../lib/api'
import { href } from '../lib/router'
import { dayLabel, easternDay, meetingStart, meetingTime } from '../lib/visitRequest'

const iso = date => date.toISOString().slice(0, 10)
const days = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

function calendarDate(month, day, offset = 0) {
  const [year, number] = month.split('-').map(Number)
  return new Date(Date.UTC(year, number - 1 + offset, day, 12))
}

function useMeetings(path, revision) {
  const [response, setResponse] = useState({ path: '', rows: [], error: '' })
  useEffect(() => {
    let active = true
    let pending = false
    async function load() {
      if (pending || document.hidden) return
      pending = true
      try {
        const rows = await request(path)
        if (active) setResponse({ path, rows, error: '' })
      } catch (err) {
        if (active) setResponse(last => ({ path, rows: last.path === path ? last.rows : [], error: err.message }))
      } finally { pending = false }
    }
    load()
    const timer = setInterval(load, 20000)
    document.addEventListener('visibilitychange', load)
    window.addEventListener('focus', load)
    return () => { active = false; clearInterval(timer); document.removeEventListener('visibilitychange', load); window.removeEventListener('focus', load) }
  }, [path, revision])
  return response.path === path ? response : { rows: [], loading: true, error: '' }
}

function Status({ value }) {
  const label = { requested: 'Requested', scheduled: 'Scheduled', cancelled: 'Cancelled' }[value]
  const color = { requested: 'bg-warn-tint text-warn', scheduled: 'bg-maroon-tint text-maroon', cancelled: 'bg-sand text-steel' }[value]
  return <span className={'chip ' + color}>{label}</span>
}

export function CalendarBrief({ revision }) {
  const { rows, error, loading } = useMeetings('/calendar/upcoming', revision)
  return <section className="card mt-4 p-4 sm:p-5" aria-labelledby="upcoming-meetings">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="section-title flex items-center gap-2" id="upcoming-meetings"><CalendarDays className="text-maroon" size={20} />Upcoming meetings</h2>
      <a className="btn-ghost" href={href('/calendar')}>Open calendar</a>
    </div>
    <Alert message={error} />
    {rows.length ? <ul className="mt-3 divide-y divide-line">{rows.map(row => {
      const date = easternDay(new Date(row.starts_at * 1000))
      return <li key={row.id}><a href={href('/calendar/' + date)} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
        <span><span className="block font-semibold text-maroon">{row.title}</span><span className="text-sm text-steel">{dayLabel(date, { weekday: 'short', month: 'short', day: 'numeric' })} · {meetingTime(row.starts_at)} ET</span></span><Status value={row.status} />
      </a></li>
    })}</ul> : !error && <p className="mt-2 text-sm text-steel">{loading ? 'Loading meetings…' : 'No upcoming meetings.'}</p>}
  </section>
}

function NewMeeting({ selected, onClose, onSaved }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const key = useRef(null)
  async function submit(event) {
    event.preventDefault()
    if (busy) return
    const { date, time, ...fields } = Object.fromEntries(new FormData(event.currentTarget))
    setBusy(true)
    setError('')
    try {
      key.current ??= crypto.randomUUID()
      const meeting = await send('/calendar', 'POST', { ...fields, duration_minutes: Number(fields.duration_minutes),
        starts_at: meetingStart(date, time), request_key: key.current })
      onSaved(meeting)
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }
  return <Sheet title="Add meeting" subtitle="Talley calendar · Eastern time" onClose={() => { if (!busy) onClose() }}>
    <form onSubmit={submit} className="space-y-4">
      <Field label="Meeting title" name="title" placeholder="e.g. Kitchen walkthrough" required maxLength={140} />
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Meeting date" name="date" type="date" defaultValue={selected < easternDay() ? easternDay() : selected} min={easternDay()} required />
        <Field label="Start time (Eastern)" name="time" type="time" required />
      </div>
      <Field label="Duration"><select name="duration_minutes" defaultValue="30" className="field">{[15,30,45,60,90,120].map(n => <option key={n} value={n}>{n} minutes</option>)}</select></Field>
      <Field label="Location (optional)" name="location" maxLength={300} />
      <Field label="Notes (optional)"><textarea className="field" rows="2" name="notes" maxLength={1200} /></Field>
      <Alert message={error} /><button className="btn-primary w-full" disabled={busy}>{busy ? 'Saving…' : 'Save meeting'}</button>
    </form>
  </Sheet>
}

function MeetingEntry({ meeting, onChanged }) {
  const [confirmCancel, setConfirmCancel] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [availability, setAvailability] = useState('')
  const [checking, setChecking] = useState(false)
  async function checkAvailability() {
    setChecking(true); setError(''); setAvailability('')
    try {
      const result = await request('/calendar/' + meeting.id + '/availability')
      setAvailability({open: 'Google Calendar: open as of this check.', busy: 'Google Calendar: busy.',
        not_connected: 'Google Calendar isn’t connected here. Check it manually before approving.',
        unavailable: 'Google Calendar could not be checked. The request stays pending.'}[result.status] || 'Availability could not be checked.')
    } catch (err) { setError(err.message) }
    finally { setChecking(false) }
  }
  async function change(status) {
    setBusy(true); setError('')
    try { await send('/calendar/' + meeting.id, 'PATCH', { status }); setConfirmCancel(false); onChanged() }
    catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }
  return <li className="border-l-[3px] border-maroon pl-3">
    <div className="flex flex-wrap items-center gap-2"><span className="flex items-center gap-1.5 text-sm font-semibold text-maroon"><Clock3 size={15} />{meetingTime(meeting.starts_at)} · {meeting.duration_minutes} min</span><Status value={meeting.status} /></div>
    <h3 className="mt-2 break-words font-semibold text-ink">{meeting.title}</h3>
    {meeting.location && <p className="mt-1 flex items-start gap-1.5 break-all text-sm text-steel"><MapPin size={15} className="mt-0.5 shrink-0" />{meeting.location}</p>}
    {meeting.notes && <p className="mt-2 whitespace-pre-line break-words text-sm text-steel">{meeting.notes}</p>}
    {meeting.job_id && <a className="mt-2 inline-block text-sm font-semibold text-maroon underline" href={href('/jobs/' + meeting.job_id)}>View walkthrough details</a>}
    {meeting.status !== 'cancelled' && <div className="mt-2 flex flex-wrap items-center gap-2">
      {meeting.status === 'requested' && meeting.starts_at * 1000 > Date.now() && <>
        <button className="btn-ghost" disabled={busy || checking} onClick={checkAvailability}>{checking ? 'Checking…' : 'Check Google availability'}</button>
        <button className="btn-ghost" disabled={busy || checking} onClick={() => change('scheduled')}>Approve in Talley</button>
      </>}
      <button type="button" className="btn-quiet" disabled={busy} onClick={() => confirmCancel ? change('cancelled') : setConfirmCancel(true)}>{confirmCancel ? 'Yes, cancel meeting' : 'Cancel meeting'}</button>
      {confirmCancel && <button className="btn-quiet" onClick={() => setConfirmCancel(false)}>Keep meeting</button>}
    </div>}
    {availability && meeting.status === 'requested' && <p role="status" className="mt-2 text-sm text-steel">{availability}</p>}
    {meeting.job_id && meeting.status === 'scheduled' && <p className="mt-2 text-sm text-steel">Scheduled in Talley. Contact the customer to confirm; no message was sent.</p>}
    <Alert message={error} />
  </li>
}

export default function CalendarPage({ initialDay }) {
  const today = easternDay()
  const [selected, setSelected] = useState(initialDay || today)
  const [creating, setCreating] = useState(false)
  const [revision, setRevision] = useState(0)
  const [notice, setNotice] = useState('')
  const month = selected.slice(0, 7)
  const first = calendarDate(month, 1)
  const next = calendarDate(month, 1, 1)
  const { rows, error, loading } = useMeetings('/calendar?start=' + iso(first) + '&end=' + iso(next), revision)
  const byDay = new Map()
  for (const row of rows) {
    const date = easternDay(new Date(row.starts_at * 1000))
    if (!byDay.has(date)) byDay.set(date, [])
    byDay.get(date).push(row)
  }
  const agenda = byDay.get(selected) || []
  const count = calendarDate(month, 0, 1).getUTCDate()
  const pad = first.getUTCDay()
  const refreshed = () => setRevision(n => n + 1)
  return <div className="workspace fade-in">
    <header className="mb-5 flex flex-wrap items-center justify-between gap-3">
      <div><h1 className="page-title">Calendar</h1><p className="mt-1 text-sm text-steel">Office meetings and property walkthroughs · Eastern time</p></div>
      <button className="btn-primary" onClick={() => setCreating(true)}><Plus size={17} />Add meeting</button>
    </header>
    <Alert message={notice} tone="ok" /><Alert message={error} />
    <div className="mt-3 grid items-start gap-4 xl:grid-cols-[minmax(0,1.45fr)_minmax(280px,1fr)]">
      <section className="card overflow-hidden" aria-label="Month calendar">
        <div className="flex items-center justify-between gap-2 bg-maroon px-4 py-4 text-white">
          <h2 className="font-serif text-xl sm:text-2xl">{dayLabel(iso(first), { month:'long', year:'numeric' })}</h2>
          <div className="flex items-center gap-1">
            <button aria-label="Previous month" className="rounded-md p-1.5 hover:bg-white/15" onClick={() => setSelected(iso(calendarDate(month, 1, -1)))}><ChevronLeft size={20} /></button>
            <button className="rounded-md border border-white/50 px-2 py-1 text-sm font-semibold hover:bg-white/15" onClick={() => setSelected(today)}>Today</button>
            <button aria-label="Next month" className="rounded-md p-1.5 hover:bg-white/15" onClick={() => setSelected(iso(next))}><ChevronRight size={20} /></button>
          </div>
        </div>
        <div className="grid grid-cols-7 bg-paper">{days.map(d => <span className="py-2 text-center text-xs font-semibold text-steel sm:text-sm" key={d}>{d}</span>)}</div>
        <div className="grid grid-cols-7 gap-px border-t border-line bg-line">
          {Array.from({length: Math.ceil((pad + count) / 7) * 7}, (_, i) => {
            const n = i - pad + 1
            if (n < 1 || n > count) return <span key={i} className="bg-paper" />
            const day = iso(calendarDate(month, n))
            const events = (byDay.get(day) || []).filter(r => r.status !== 'cancelled')
            const active = day === selected
            return <button key={i} className={'flex min-h-[49px] min-w-0 flex-col items-start gap-1 p-1.5 text-sm sm:min-h-[72px] sm:p-2 ' + (active ? 'bg-maroon-tint ring-1 ring-inset ring-maroon' : 'bg-white hover:bg-paper')} aria-pressed={active} aria-current={day === today ? 'date' : undefined}
              aria-label={dayLabel(day) + ', ' + events.length + ' meetings'} onClick={() => setSelected(day)}>
              <span className={'flex size-6 items-center justify-center rounded-full font-semibold ' + (day === today ? 'bg-maroon text-white' : 'text-ink')}>{n}</span>
              {events.length > 0 && <><span className="ml-1 size-1.5 rounded-full bg-maroon sm:hidden" /><span className="hidden w-full truncate text-left text-xs text-maroon sm:block">{events[0].title}</span></>}
            </button>
          })}
        </div>
      </section>
      <section className="card p-4 sm:p-5" aria-label="Day agenda">
        <p className="eyebrow text-maroon">Day agenda</p><h2 className="mt-1 font-serif text-2xl">{dayLabel(selected)}</h2>
        {agenda.length ? <ul className="mt-4 space-y-4">{agenda.map(m => <MeetingEntry key={m.id} meeting={m} onChanged={refreshed} />)}</ul>
          : <p className="mt-3 text-steel">{loading ? 'Loading meetings…' : error ? 'Meeting details are unavailable.' : 'No meetings on this day.'}</p>}
      </section>
    </div>
    {creating && <NewMeeting selected={selected} onClose={() => setCreating(false)} onSaved={m => {
      setCreating(false); setSelected(easternDay(new Date(m.starts_at * 1000))); setNotice('Meeting added to the Talley calendar.'); refreshed()
    }} />}
  </div>
}
