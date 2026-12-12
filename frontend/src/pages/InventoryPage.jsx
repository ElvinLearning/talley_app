import { useEffect, useRef, useState } from 'react'
import { Boxes, ArrowDownToLine, CircleAlert, History, Plus, TrendingUp } from 'lucide-react'
import { Alert, Field, Loading, LoadError, Tag } from '../components/ui'
import Sheet from '../components/Sheet'
import { request, send } from '../lib/api'
import { dollars } from '../lib/format'
import { href } from '../lib/router'

const quantity = m => (m / 1000).toLocaleString('en-US', { maximumFractionDigits: 3 })
const dateLabel = t => new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', dateStyle: 'medium' }).format(new Date(t))
const kinds = { receive: 'Received', issue: 'Issued to job', return: 'Returned from job', count: 'Physical count' }
const fields = el => Object.fromEntries(new FormData(el))
const officeDate = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date())

function InventoryForm({ type, item, jobs, onClose, onSaved }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [kind, setKind] = useState('receive')
  const operation = useRef(null)
  const needsJob = kind === 'issue' || kind === 'return'
  const title = { create: 'Add material', edit: 'Edit material', move: 'Record stock movement', quote: 'Add supplier quote' }[type]
  async function submit(event) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    const f = fields(event.currentTarget)
    try {
      const path = '/inventory/items' + (item ? '/' + item.id : '')
      if (type === 'create' || type === 'edit') {
        await send(path, type === 'create' ? 'POST' : 'PATCH', type === 'create' ? f : { ...f, archived: f.archived === 'on' })
      } else if (type === 'quote') {
        await send(path + '/quotes', 'POST', f)
      } else {
        const data = { ...f, job_id: needsJob ? Number(f.job_id) : null, expected_on_hand_milli: kind === 'count' ? item.on_hand_milli : null }
        const signature = JSON.stringify(data)
        if (operation.current?.signature !== signature) operation.current = { signature, key: crypto.randomUUID() }
        await send(path + '/movements', 'POST', { ...data, request_key: operation.current.key })
      }
      onSaved(type === 'move' ? 'Stock movement saved.' : type === 'quote' ? 'Supplier quote saved.' : 'Material saved.')
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }
  return <Sheet title={title} subtitle={item ? item.name + ' · ' + item.sku : 'One SKU and one stock unit per material'} onClose={() => { if (!busy) onClose() }}>
    <form className="space-y-4" onSubmit={submit}>
      {(type === 'create' || type === 'edit') && <>
        <Field label="Material name" name="name" defaultValue={item?.name} required maxLength={120} />
        {type === 'create' && <div className="grid grid-cols-2 gap-3">
          <Field label="SKU" name="sku" placeholder="PLY-34" required maxLength={32} pattern="[A-Za-z0-9][A-Za-z0-9_.\-]*" />
          <Field label="Stock unit" name="unit" placeholder="sheet" required maxLength={30} />
        </div>}
        <Field label="Storage location" name="storage" defaultValue={item?.storage} maxLength={120} />
        <Field label="Reorder point" name="reorder_point" type="number" inputMode="decimal" min="0" max="1000000" step=".001"
          defaultValue={item ? item.reorder_milli / 1000 : 0} required hint="At or below this balance, the material is flagged." />
        {type === 'edit' && <label className="flex items-center gap-2 text-sm"><input type="checkbox" name="archived"
          defaultChecked={!!item.archived} disabled={item.on_hand_milli !== 0} /> Archive material (zero stock only)</label>}
      </>}
      {type === 'move' && <>
        <p className="rounded-lg bg-sand px-3 py-2 text-sm"><strong>{quantity(item.on_hand_milli)} {item.unit}</strong> on hand</p>
        <Field label="Movement type"><select className="field" name="kind" value={kind} onChange={e => setKind(e.target.value)}>
          <option value="receive">Receive stock</option><option value="issue">Issue to job</option>
          <option value="return">Return from job</option><option value="count">Record physical count</option>
        </select></Field>
        <Field label={(kind === 'count' ? 'Counted total' : 'Quantity') + ' (' + item.unit + ')'} name="quantity"
          type="number" inputMode="decimal" min={kind === 'count' ? '0' : '.001'} max="1000000" step=".001" required />
        {needsJob && <Field label="Job"><select name="job_id" className="field" required defaultValue="">
          <option value="" disabled>Select job</option>{jobs.map(j => <option key={j.id} value={j.id}>{j.name} (#{j.id})</option>)}
        </select></Field>}
        <Field label="Reason or reference" name="note" maxLength={300} required placeholder={kind === 'count' ? 'e.g. Friday shelf count' : 'e.g. Delivery reference'} />
      </>}
      {type === 'quote' && <>
        <Field label="Supplier or location" name="supplier" maxLength={120} required hint="Use the same name for later quotes on this product." />
        <div className="grid grid-cols-2 gap-3">
          <Field label="Quote date (Eastern)" name="observed_on" type="date" max={officeDate()} defaultValue={officeDate()} required />
          <Field label="Quoted total (USD)" name="quote_total" type="number" min=".01" max="1000000" step=".01" required inputMode="decimal" />
        </div>
        <Field label={'Quantity quoted (stock unit: ' + item.unit + ')'} name="quote_quantity" type="number" min=".001" max="1000000" step=".001" required inputMode="decimal"
          hint={'Enter 1 for a per-unit quote, or the number of stock units included. A $48 pack with 4 units is recorded as $12 per unit.'} />
        <Field label="Quote reference" name="reference" placeholder="e.g. Vendor quote number" maxLength={300} required hint="Use the same product grade, supplier location, and pricing tier. Exclude tax and freight." />
      </>}
      <Alert message={error} />
      <button className="btn-primary w-full" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
    </form>
  </Sheet>
}

function MoveList({ rows }) {
  if (!rows.length) return <p className="text-sm text-steel">No stock movements yet.</p>
  return <ul className="divide-y divide-line">{rows.map(m => <li key={m.id} className="flex flex-wrap items-start justify-between gap-2 py-3">
    <div className="min-w-0">
      <p className="break-words font-semibold">{kinds[m.kind]} · {m.name}</p>
      <p className="break-words text-sm text-steel">{dateLabel(m.created_at)} · {m.actor} · {m.note}</p>
      {m.job_id && <a className="text-sm font-semibold text-maroon underline" href={href('/jobs/' + m.job_id)}>{m.job_name || 'Job #' + m.job_id}</a>}
    </div>
    <p className="text-sm tabular"><strong>{m.delta_milli >= 0 ? '+' : ''}{quantity(m.delta_milli)} {m.unit}</strong> · balance {quantity(m.balance_milli)}</p>
  </li>)}</ul>
}

function PriceChart({ series, projection }) {
  if (!series.length) return null
  const last = series.length - 1, ys = series.map(x => x.unit_cents), min = Math.min(...ys,projection.estimate_cents ?? Infinity)
  const max = Math.max(...ys,projection.estimate_cents ?? -Infinity), span = Math.max(max-min,1)
  const start = Date.parse(series[0].observed_on), stop = Date.parse(projection.forecast_date || series[last].observed_on)
  const x = date => 12 + 376*((Date.parse(date)-start)/Math.max(stop-start,86400000))
  const y = cost => 104 - 87*(cost-min)/span
  const polyline = series.map(s => x(s.observed_on)+','+y(s.unit_cents)).join(' ')
  return <svg viewBox="0 0 400 122" className="w-full rounded-lg border border-line bg-sand" role="img" aria-label="Supplier quote history; dashed segment is the forecast. Exact prices are listed below.">
    {[18,47,76,105].map(v => <line key={v} x1="8" y1={v} x2="392" y2={v} stroke="#d8cec1" />)}
    <polyline points={polyline} stroke="#6d2431" strokeWidth="2.5" fill="none" />
    {series.map(s => <circle key={s.observed_on} cx={x(s.observed_on)} cy={y(s.unit_cents)} r="3.5" fill="#6d2431" />)}
    {projection.status === 'available' && <line x1={x(series[last].observed_on)} y1={y(ys[last])}
      x2={x(projection.forecast_date)} y2={y(projection.estimate_cents)} stroke="#545045" strokeWidth="2" strokeDasharray="6 4" />}
  </svg>
}

function Forecast({ itemId, revision }) {
  const [supplier, setSupplier] = useState('')
  const [horizon, setHorizon] = useState('30')
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  useEffect(() => {
    let active = true
    setError('')
    setLoading(true)
    request('/inventory/items/' + itemId + '/forecast?horizon=' + horizon + (supplier ? '&supplier=' + encodeURIComponent(supplier) : ''))
      .then(d => { if (active) setData(d) }).catch(e => {if (active) setError(e.message)})
      .finally(() => { if (active) setLoading(false) })
    return () => {active = false}
  },[itemId, supplier, horizon, revision])
  const p = data?.projection
  return <section className="card space-y-4 p-4 sm:p-5" aria-labelledby="price-heading">
    <div><h2 id="price-heading" className="section-title flex gap-2"><TrendingUp size={19} aria-hidden="true" /> Supplier price outlook</h2>
    <p className="mt-1 text-sm text-steel">A budgeting estimate from your saved quotes, not live market prices.</p></div>
    <div className="grid grid-cols-2 gap-3">
      <Field label="Supplier"><select className="field" value={supplier || data?.supplier || ''} onChange={e => setSupplier(e.target.value)}>
        {!(data?.suppliers?.length) && <option value="">No quotes yet</option>}
        {data?.suppliers?.map(x => <option value={x.supplier_key} key={x.supplier_key}>{x.supplier}</option>)}
      </select></Field>
      <Field label="Forecast horizon"><select className="field" value={horizon} onChange={e => setHorizon(e.target.value)}>
        {[14,30,60].map(n => <option key={n} value={n}>{n} days</option>)}
      </select></Field>
    </div>
    <Alert message={error} />
    {loading && <Loading label="Checking quote history…" />}
    {!error && !loading && p && <>
      {p.status === 'available' ? <div className="rounded-lg bg-maroon-tint p-4">
        <p className="eyebrow text-maroon">Estimate on {p.forecast_date}</p>
        <p className="py-1 font-serif text-3xl text-maroon">{dollars(p.estimate_cents)}</p>
        <p className="text-sm text-steel">{p.model === 'trend' ? 'Trend used' : 'Last quote carried forward'} · compared against {p.holdouts} later quotes</p>
        <p className="mt-1 text-sm text-steel">Historical error averaged {dollars(p.mae_cents)} per unit across quote gaps with a median of {p.median_test_gap_days} days. That is not a validated {p.horizon_days}-day error. Recent quote range: {dollars(p.recent_low_cents)}–{dollars(p.recent_high_cents)}.</p>
      </div> : <p className="rounded-lg bg-sand p-3 text-sm">{p.status === 'stale' ? 'No forecast: the latest quote is more than 45 days old.' : 'No forecast yet. Add at least six dated quotes for this supplier spanning four weeks.'}</p>}
      {data.series.length > 0 && <figure className="space-y-1">
        <PriceChart series={data.series} projection={p} />
        <figcaption className="flex flex-wrap justify-between gap-1 text-xs text-steel">
          <span>Actual quotes from {data.series[0].observed_on}</span>
          {p.forecast_date && <span>Dashed: {p.forecast_date} estimate</span>}
        </figcaption>
      </figure>}
      {data.series.length > 0 && <details><summary className="cursor-pointer text-sm font-semibold text-maroon">Quote history ({data.series.length})</summary>
        <ul className="mt-2 divide-y divide-line">{[...data.series].reverse().map(s => <li key={s.observed_on} className="flex flex-wrap justify-between gap-2 py-2 text-sm">
          <span className="break-all">{s.observed_on} · {s.reference}</span><strong>{dollars(s.unit_cents)}</strong>
        </li>)}</ul>
      </details>}
    </>}
  </section>
}

function HistoryPanel({ itemId, revision }) {
  const [items, setItems] = useState([])
  const [next, setNext] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let ok = true; setBusy(true); setError('')
    request('/inventory/items/' + itemId + '/movements')
      .then(r => {if(ok){setItems(r.rows);setNext(r.next_before)}}).catch(e => {if(ok)setError(e.message)})
      .finally(() => {if(ok)setBusy(false)})
    return () => {ok=false}
  },[itemId,revision])
  async function more(){
    setBusy(true);setError('')
    try {const r=await request('/inventory/items/'+itemId+'/movements?before='+next);setItems(x=>[...x,...r.rows]);setNext(r.next_before)}
    catch(e){setError(e.message)} finally{setBusy(false)}
  }
  return <section className="card space-y-3 p-4 sm:p-5">
    <h2 className="section-title flex gap-2"><History size={19} aria-hidden="true" /> Material history</h2>
    <Alert message={error} />{!(busy && !items.length) && <MoveList rows={items} />}
    {next && <button className="btn-ghost" onClick={more} disabled={busy}>{busy ? 'Loading…':'Load older movements'}</button>}
  </section>
}

export default function InventoryPage() {
  const [data,setData]=useState(null), [error,setError]=useState(''), [notice,setNotice]=useState('')
  const [selected,setSelected]=useState(null), [query,setQuery]=useState(''), [filter,setFilter]=useState('active')
  const [form,setForm]=useState(null), [revision,setRevision]=useState(0)
  useEffect(()=>{
    let live=true
    request('/inventory').then(d=>{if(live){setData(d);setError('')}}).catch(e=>{if(live)setError(e.message)})
    return ()=>{live=false}
  },[revision])
  const refresh=()=>setRevision(x=>x+1)
  const saved=message=>{setForm(null);setNotice(message);refresh()}
  const shown=data?.items.filter(i=>(filter==='archived'?i.archived:!i.archived&&(filter!=='low'||i.low_stock)) &&
    [i.name,i.sku,i.storage].some(x=>x.toLowerCase().includes(query.trim().toLowerCase()))) ?? []
  const item=data?.items.find(x=>x.id===selected)
  return <div className="workspace fade-in space-y-4">
    <header className="flex flex-wrap items-end justify-between gap-3">
      <div><p className="eyebrow text-maroon">Talley field board · Office</p><h1 className="page-title">Materials & stock</h1>
      <p className="mt-2 text-sm text-steel">See what’s on the shelf, where it went, and what replacement stock might cost.</p></div>
      {data && <button className="btn-primary" onClick={()=>setForm('create')}><Plus size={18} aria-hidden="true" />Add material</button>}
    </header>
    <Alert tone="ok" message={notice} />
    {!data && (error?<LoadError message={error} onRetry={refresh}/>:<Loading label="Opening materials…" />)}
    {error && data && <Alert message={error} />}
    {data && <>
      <section aria-label="Stock dashboard" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[['Active materials',data.summary.active,Boxes],['At or below reorder',data.summary.low,CircleAlert],['Out of stock',data.summary.out,ArrowDownToLine],['With supplier quotes',data.summary.quoted,TrendingUp]].map(([k,v,Icon])=>
          <article key={k} className="card p-4"><Icon size={19} className="text-maroon" aria-hidden="true" /><p className="mt-2 text-sm text-steel">{k}</p><p className="mt-1 font-serif text-3xl tabular">{v}</p></article>)}
      </section>
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,.9fr)]">
        <section className="card min-w-0 space-y-3 p-4 sm:p-5" aria-labelledby="materials-heading">
          <h2 className="section-title" id="materials-heading">Materials</h2>
          <div className="grid gap-3 sm:grid-cols-[1fr_auto]">
            <Field label="Search materials" placeholder="Name, SKU or location" type="search" value={query} onChange={e=>setQuery(e.target.value)} />
            <Field label="Show"><select className="field" value={filter} onChange={e=>setFilter(e.target.value)}>
              <option value="active">Active stock</option><option value="low">Needs reorder</option><option value="archived">Archived</option>
            </select></Field>
          </div>
          {shown.length ? <ul className="divide-y divide-line">{shown.map(i=><li key={i.id}>
            <button type="button" aria-pressed={selected===i.id} onClick={()=>setSelected(i.id)} className="flex min-h-[68px] w-full flex-wrap items-center justify-between gap-2 rounded-md px-2 py-3 text-left hover:bg-sand aria-pressed:bg-maroon-tint">
              <span className="min-w-0"><strong className="block break-words">{i.name}</strong><span className="text-sm text-steel">{i.sku}{i.storage?' · '+i.storage:''}</span></span>
              <span className="text-right"><strong className="block tabular">{quantity(i.on_hand_milli)} {i.unit}</strong>
                {i.low_stock && <Tag tone={i.on_hand_milli===0?'danger':'warn'}>{i.on_hand_milli===0?'Out of stock':'Reorder'}</Tag>}
              </span>
            </button>
          </li>)}</ul> : <p className="rounded-lg bg-sand p-3 text-sm text-steel">{data.items.length?'No materials match this view.':'Add a material, then record a receipt or starting count.'}</p>}
        </section>
        <div className="min-w-0 space-y-4">
        {item ? <>
          <section className="card p-4 sm:p-5">
            <p className="eyebrow text-maroon">{item.sku} {item.archived ? '· Archived' : ''}</p><h2 className="mt-1 break-words font-serif text-2xl">{item.name}</h2>
            <p className="mt-2 text-sm text-steel">Reorder at {quantity(item.reorder_milli)} {item.unit} · <strong>{item.days_cover==null?'Not enough usage to estimate coverage':item.days_cover+' days of cover at recent usage'}</strong></p>
            <div className="mt-4 flex flex-wrap gap-2">
              {!item.archived && <><button className="btn-primary" onClick={()=>setForm('move')}>Record movement</button>
                <button className="btn-ghost" onClick={()=>setForm('quote')}>Add quote</button></>}
              <button className="btn-ghost" onClick={()=>setForm('edit')}>Edit material</button>
            </div>
          </section>
          <Forecast key={'price-'+item.id} itemId={item.id} revision={revision} />
          <HistoryPanel key={'history-'+item.id} itemId={item.id} revision={revision} />
        </> : <section className="card space-y-3 p-4 sm:p-5"><h2 className="section-title">Recent stock activity</h2>
          <MoveList rows={data.recent_movements} /><p className="text-sm text-steel">Select a material to see its quote and stock history.</p></section>}
        </div>
      </div>
      {form && <InventoryForm type={form} item={form==='create'?null:item} jobs={data.jobs} onClose={()=>setForm(null)} onSaved={saved}/>}
    </>}
  </div>
}
