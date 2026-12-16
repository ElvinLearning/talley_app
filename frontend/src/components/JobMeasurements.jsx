import { useEffect, useRef, useState } from 'react'
import { Loader2, Ruler, Trash2, Upload } from 'lucide-react'
import { Alert } from './ui'
import { API_BASE, request } from '../lib/api'
import { shortDate } from '../lib/format'

const n = (value, digits = 0) =>
  value == null ? '–' : Number(value).toLocaleString('en-US', { maximumFractionDigits: digits })

// 61.02 ft -> 61' 0"
function ftIn(value) {
  if (value == null) return '–'
  let ft = Math.floor(value)
  let inch = Math.round((value - ft) * 12)
  if (inch === 12) { ft += 1; inch = 0 }
  return `${ft}' ${inch}"`
}

function Stat({ label, value, unit }) {
  return <div className="rounded-lg border border-line bg-white px-3 py-2">
    <div className="text-xs text-steel">{label}</div>
    <div className="text-lg font-semibold tabular-nums">{value}{unit && <span className="ml-1 text-sm font-normal text-steel">{unit}</span>}</div>
  </div>
}

function Magicplan({ data }) {
  const floors = [...new Set(data.rooms.map((r) => r.floor))]
  return <div className="space-y-3">
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
      <Stat label="Floor area" value={n(data.total_sqft, 1)} unit="sq ft" />
      <Stat label="Wall area" value={n(data.wall_sqft)} unit="sq ft" />
      <Stat label="Rooms" value={data.room_count} />
    </div>
    {floors.map((floor) => {
      const rooms = data.rooms.filter((r) => r.floor === floor)
      const total = data.floors.find((f) => f.name === floor)?.sqft
      return <div key={floor || 'rooms'} className="overflow-x-auto">
        <table className="w-full text-sm" aria-label={`Rooms on ${floor || 'this floor'}`}>
          <caption className="pb-1 text-left font-medium">{floor || 'Rooms'}{total != null && <span className="ml-2 font-normal text-steel">{n(total, 1)} sq ft</span>}</caption>
          <thead><tr className="text-left text-xs text-steel">
            <th className="py-1 pr-2 font-normal">Room</th><th className="pr-2 font-normal">Size</th>
            <th className="pr-2 text-right font-normal">Floor sq ft</th><th className="text-right font-normal">Wall sq ft</th>
          </tr></thead>
          <tbody>{rooms.map((r, i) => <tr key={i} className="border-t border-line align-top">
            <td className="py-1.5 pr-2">{r.name}</td>
            <td className="py-1.5 pr-2">
              <div className="whitespace-nowrap">{ftIn(r.width_ft)} × {ftIn(r.length_ft)}</div>
              <div className="text-xs text-steel">{r.ceiling_ft != null ? `${ftIn(r.ceiling_ft)} ceiling, ` : ''}{ftIn(r.perimeter_ft)} around</div>
            </td>
            <td className="py-1.5 pr-2 text-right tabular-nums">{n(r.floor_sqft, 1)}</td>
            <td className="py-1.5 text-right tabular-nums">{r.wall_sqft == null ? <span className="text-steel" title="The scan has no ceiling height for this room">no height</span> : n(r.wall_sqft)}</td>
          </tr>)}</tbody>
        </table>
      </div>
    })}
    {data.notes.length > 0 && <div>
      <div className="text-sm font-medium">Notes from the scan</div>
      <ul className="mt-1 space-y-1 text-sm">{data.notes.map((note, i) =>
        <li key={i}><span className="text-steel">{note.where}:</span> {note.text}</li>)}</ul>
    </div>}
    <p className="text-xs text-steel">Wall area is the distance around each room times its ceiling height, before doors and windows.</p>
  </div>
}

function Waste({ title, rows }) {
  if (!rows?.length) return null
  return <div className="overflow-x-auto">
    <table className="w-full text-sm" aria-label={title}>
      <caption className="pb-1 text-left font-medium">{title}</caption>
      <thead><tr className="text-left text-xs text-steel"><th className="py-1 pr-3 font-normal">Extra for waste</th><th className="pr-3 text-right font-normal">Sq ft</th><th className="text-right font-normal">Squares</th></tr></thead>
      <tbody>{rows.map((row) => <tr key={row.waste_pct} className="border-t border-line">
        <td className="py-1 pr-3">{row.waste_pct ? `+${row.waste_pct}%` : 'None'}</td>
        <td className="pr-3 text-right tabular-nums">{n(row.sqft)}</td>
        <td className="text-right tabular-nums">{n(row.squares, 2)}</td>
      </tr>)}</tbody>
    </table>
  </div>
}

function Hover({ data }) {
  const lengths = [['Eaves', data.eaves_ft], ['Rakes', data.rakes_ft], ['Ridges and hips', data.ridges_hips_ft],
    ['Valleys', data.valleys_ft], ['Drip edge', data.drip_edge_ft], ['Flashing', data.flashing_ft], ['Step flashing', data.step_flashing_ft]]
    .filter(([, v]) => v != null)
  return <div className="space-y-3">
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
      <Stat label="Roof area" value={n(data.roof_sqft)} unit="sq ft" />
      <Stat label="Roof pitch" value={data.pitch || '–'} />
      <Stat label="Footprint" value={n(data.footprint_sqft)} unit="sq ft" />
      {data.stucco_sqft != null && <Stat label="Stucco" value={n(data.stucco_sqft)} unit="sq ft" />}
      {data.brick_sqft != null && <Stat label="Brick" value={n(data.brick_sqft)} unit="sq ft" />}
      <Stat label="Windows and doors" value={`${data.windows} / ${data.doors}`} />
    </div>
    <Waste title="Roof" rows={data.roof_waste} />
    <Waste title="Siding and trim" rows={data.siding_waste} />
    <Waste title="Siding with small openings filled" rows={data.siding_with_openings_waste} />
    {lengths.length > 0 && <div className="grid grid-cols-2 gap-x-4 text-sm sm:grid-cols-3">
      {lengths.map(([label, v]) => <div key={label} className="flex justify-between border-t border-line py-1"><span>{label}</span><span className="tabular-nums">{ftIn(v)}</span></div>)}
    </div>}
  </div>
}

export default function JobMeasurements({ jobId }) {
  const [state, setState] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [open, setOpen] = useState(null)
  const input = useRef(null)
  const path = `/jobs/${jobId}/measurements`

  useEffect(() => {
    let live = true
    request(path).then((data) => { if (live) { setState(data); setOpen(data.items[0]?.id ?? null) } })
      .catch((err) => live && setError(err.message))
    return () => { live = false }
  }, [path])

  async function upload(event) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    if (!/\.pdf$/i.test(file.name) && file.type !== 'application/pdf') { setError('Choose the PDF report from Magicplan or HOVER.'); return }
    setBusy(true)
    setError('')
    try {
      const body = new FormData()
      body.append('report', file)
      const response = await fetch(`${API_BASE}${path}`, { method: 'POST', body, credentials: 'same-origin', headers: { 'X-Talley-Request': '1' } })
      const data = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'That report could not be added. Try again.')
      setState((s) => ({ ...s, items: [data, ...s.items] }))
      setOpen(data.id)
    } catch (err) {
      setError(err.message === 'Failed to fetch' ? "Can't reach the server. Check your connection and try again." : err.message)
    } finally { setBusy(false) }
  }

  async function remove(item) {
    if (!window.confirm(`Remove the measurements from ${item.filename}?`)) return
    try {
      await request(`${path}/${item.id}`, { method: 'DELETE' })
      setState((s) => ({ ...s, items: s.items.filter((i) => i.id !== item.id) }))
    } catch (err) { setError(err.message) }
  }

  if (!state && !error) return null
  if (state && !state.can_import && !state.items.length) return null
  return <section className="card p-4 sm:p-5" aria-labelledby="measurements-title">
    <div className="flex items-start justify-between gap-3">
      <div>
        <h2 id="measurements-title" className="flex items-center gap-2 text-lg font-semibold"><Ruler size={18} aria-hidden />Measurements</h2>
        <p className="text-sm text-steel">Add the PDF report from Magicplan or HOVER and the sizes show up here.</p>
      </div>
      {state?.can_import && <>
        <input ref={input} type="file" accept="application/pdf,.pdf" className="sr-only" onChange={upload} aria-label="Measurement report PDF" />
        <button type="button" className="btn-primary shrink-0" disabled={busy} onClick={() => input.current?.click()}>
          {busy ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <Upload size={16} aria-hidden />}
          <span className="ml-1">{busy ? 'Reading…' : 'Add report'}</span>
        </button>
      </>}
    </div>
    {busy && <p className="mt-3 text-sm" role="status">Just a sec, pulling the sizes from your report…</p>}
    <Alert message={error} />
    {state?.items.length === 0 && !busy && <p className="mt-3 text-sm text-steel">No reports yet. In Magicplan, open the project and share the PDF report. In HOVER, download the measurements PDF.</p>}
    <div className="mt-3 space-y-3">
      {state?.items.map((item) => <div key={item.id} className="rounded-lg border border-line">
        <div className="flex items-center justify-between gap-2 px-3 py-2">
          <button type="button" className="min-w-0 flex-1 text-left" aria-expanded={open === item.id} onClick={() => setOpen(open === item.id ? null : item.id)}>
            <span className="font-medium">{item.source === 'hover' ? 'Outside (HOVER)' : 'Inside (Magicplan)'}</span>
            <span className="ml-2 truncate text-sm text-steel">{item.filename} · {shortDate(item.created_at)}</span>
          </button>
          {state.can_import && <button type="button" className="btn-ghost" aria-label={`Remove ${item.filename}`} onClick={() => remove(item)}><Trash2 size={16} aria-hidden /></button>}
        </div>
        {open === item.id && <div className="border-t border-line p-3">
          {item.source === 'hover' ? <Hover data={item.data} /> : <Magicplan data={item.data} />}
        </div>}
      </div>)}
    </div>
  </section>
}
