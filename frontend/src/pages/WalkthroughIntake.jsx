import { useEffect, useRef, useState } from 'react'
import { CalendarDays, CheckCircle2, Copy, MapPin } from 'lucide-react'
import VisitHandoff from '../components/VisitHandoff'
import Logo from '../components/Logo'
import { Alert, BackLink, Field, LoadError, Loading } from '../components/ui'
import { request, send } from '../lib/api'
import { href } from '../lib/router'

const QUESTIONS = [
  ['project_type', 'What kind of project is this?', ['Kitchen', 'Bathroom', 'Addition', 'Whole property', 'Other']],
  ['timeline', 'When would you like work to start?', ['As soon as possible', 'Within 3 months', '3–6 months', 'Planning ahead']],
  ['budget', 'What budget are you considering?', ['Under $10,000', '$10,000–$50,000', '$50,000+', 'Still deciding']],
]

export function WalkthroughIntake({ clientVisit = false }) {
  const [config, setConfig] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null)
  const [details, setDetails] = useState(null)
  const key = useRef(null)
  const sampleMode = Boolean(config?.demo && !clientVisit)
  const initial = sampleMode ? config.sample : details
  async function load() {
    try { setConfig(await request('/public/walkthrough')); setError('') }
    catch (err) { setError(err.message) }
  }
  useEffect(() => { load() }, [])
  async function submit(event) {
    event.preventDefault()
    if (busy) return
    const form = Object.fromEntries(new FormData(event.currentTarget))
    if (clientVisit) setDetails(form)
    if (clientVisit && config.demo) {
      setResult({ handoff: true, recorded: false })
      return
    }
    key.current ??= crypto.randomUUID()
    setBusy(true)
    setError('')
    try {
      const response = await send('/public/walkthrough', 'POST', { ...form, request_key: key.current })
      setResult(clientVisit && !response.booking_url ? { handoff: true, recorded: true } : response)
    }
    catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }

  return <main className="min-h-dvh bg-sand px-4 py-8 sm:py-14">
    <div className="mx-auto max-w-xl">
      <header className="mb-7 flex items-center gap-3"><Logo size={44} /><span className="font-semibold">A E Talley Construction</span></header>
      {result?.handoff ? <VisitHandoff details={details} recorded={result.recorded} onBack={result.recorded ? undefined : () => setResult(null)} /> : result ? <section className="card p-6 sm:p-8" aria-live="polite">
        <CheckCircle2 className="mb-4 text-ok" size={32} />
        <h1 className="page-title">{result.demo ? 'Sample request saved' : 'Walkthrough request received'}</h1>
        <p className="my-4 text-steel">{result.demo ? 'The sample lead is in the demo workspace. In the private workspace, clients can now choose a time on the office calendar once a booking link is connected.' : result.booking_url ? 'Choose an available time on our booking calendar to confirm your property visit.' : 'Our office will review your project and contact you to arrange a visit. A date has not been set yet.'}</p>
        {result.booking_url && <a className="btn-primary" href={result.booking_url}>Choose a walkthrough time</a>}
        {result.demo && <a className="btn-ghost" href={href('/walkthroughs')}>View sample request in the office</a>}
      </section> : <>
        <h1 className="page-title">Request a property walkthrough</h1>
        <p className="mt-2 mb-5 text-steel">Tell us where the work is and what you have in mind so we can prepare for your visit.</p>
        {!config ? error ? <LoadError message={error} onRetry={load} /> : <Loading /> :
          <form className="card space-y-5 p-5 sm:p-7" onSubmit={submit}>
            {sampleMode && <Alert tone="warn" message="Demo questionnaire. Sample contact and property details are provided. Try the project, timing and budget choices below." />}
            <Field label="Your name" name="name" required maxLength={160} autoComplete="name" readOnly={sampleMode} defaultValue={initial?.name} />
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Email" name="email" type="email" required autoComplete="email" maxLength={254} readOnly={sampleMode} defaultValue={initial?.email} />
              <Field label="Phone (optional)" name="phone" type="tel" autoComplete="tel" maxLength={40} readOnly={sampleMode} defaultValue={initial?.phone} />
            </div>
            <Field label="Property address and city" name="address" autoComplete="street-address" required minLength={5} maxLength={300} readOnly={sampleMode} defaultValue={initial?.address} />
            {QUESTIONS.map(([name, label, options], index) => <div key={name} className="space-y-5">
              <Field label={label}><select className="field" name={name} required defaultValue={initial?.[name] || ''}><option value="" disabled>Select one</option>{options.map(option => <option key={option}>{option}</option>)}</select></Field>
              {index === 0 && <Field label="What would you like us to look at?"><textarea className="field" name="scope" required minLength={10} maxLength={2500} rows={3} readOnly={sampleMode} defaultValue={initial?.scope} /></Field>}
            </div>)}
            {clientVisit && config.demo && <p className="text-sm text-steel">Next, send your request to Anthony by calendar invitation or email.</p>}
            <Alert message={error} />
            <button className="btn-primary w-full" disabled={busy}>{busy ? 'Submitting…' : sampleMode ? 'Submit sample request' : clientVisit && config.demo ? 'Continue to visit request' : 'Request walkthrough'}</button>
          </form>}
      </>}
    </div>
  </main>
}

export function WalkthroughOffice() {
  const [data, setData] = useState(null)
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  async function load() {
    try {
      const response = await request('/walkthroughs')
      setData(response)
      setUrl(response.booking_url)
      setError('')
    } catch (err) { setError(err.message) }
  }
  useEffect(() => { load() }, [])
  const intake = new URL(href('/property-visit'), window.location.href).href
  async function save(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const response = await send('/walkthroughs/settings', 'PUT', { booking_url: url.trim() })
      setData({ ...data, booking_url: response.booking_url })
      setMessage(response.booking_url ? 'Booking calendar saved.' : 'Booking calendar removed.')
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }
  async function copy() {
    try { await navigator.clipboard.writeText(intake); setMessage('Questionnaire link copied.') }
    catch { setError('Open the questionnaire and copy the address from your browser.') }
  }
  return <div className="workspace !max-w-3xl space-y-5">
    <BackLink to="/today">Today</BackLink>
    <h1 className="page-title">Property walkthroughs</h1>
    {!data ? error ? <LoadError message={error} onRetry={load} /> : <Loading /> : <>
      <section className="card space-y-4 p-5">
        <h2 className="section-title">Client questionnaire</h2>
        <p className="text-steel">{data.demo ? 'Share this link with clients to collect project details and propose a time to Anthony. Sample requests for the demo can be tried separately.' : 'Clients share their scope, property address, budget and timeline. Each request appears in Jobs as a lead.'}</p>
        <div className="flex flex-wrap gap-2"><a className="btn-primary" href={intake}>Open questionnaire</a><button className="btn-ghost" onClick={copy}><Copy size={16} />Copy link</button>{data.demo && <a href={href('/request-walkthrough')} className="btn-ghost">Try sample request</a>}</div>
      </section>
      <section className="card p-5">
        <h2 className="section-title flex items-center gap-2"><CalendarDays size={19} />Booking calendar</h2>
        {data.demo ? <p className="mt-2 text-steel">For a real visit, clients can propose a time to Anthony by Google Calendar or email. Anthony confirms the visit when he receives the request.</p> :
          <form onSubmit={save} className="mt-3 space-y-3"><Field label="Appointment booking link" hint="Clients see this link after submitting the questionnaire. Leave it empty for office follow-up." type="url" value={url} onChange={e => setUrl(e.target.value)} placeholder="https://" maxLength={1500} /><button className="btn-ghost" disabled={busy}>Save calendar</button></form>}
      </section>
      <Alert message={error} /><Alert message={message} tone="ok" />
      <section className="card p-5">
        <div className="flex items-center justify-between"><h2 className="section-title">Recent requests</h2><button className="btn-ghost" onClick={load}>Refresh</button></div>
        {data.requests.length ? <ul className="mt-3 divide-y divide-line">{data.requests.map(item => <li key={item.id}><a href={href('/jobs/' + item.id)} className="block py-3 font-semibold text-maroon">{item.contact} · {item.name}<span className="mt-1 flex items-center gap-1 text-sm font-normal text-steel"><MapPin size={15} />{item.address}</span></a></li>)}</ul> : <p className="mt-3 text-steel">Walkthrough requests will appear here.</p>}
      </section>
    </>}
  </div>
}
