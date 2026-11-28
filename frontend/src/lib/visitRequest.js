export const VISIT_EMAIL = 'anthony@aetalleycms.com'
export const VISIT_TIME_ZONE = 'America/New_York'

export function visitSummary(form) {
  return [
    'Property walkthrough request',
    'Name: ' + form.name,
    'Contact email: ' + form.email,
    form.phone && 'Phone: ' + form.phone,
    'Property: ' + form.address,
    'Project: ' + form.project_type,
    'Scope: ' + form.scope,
    'Timeline: ' + form.timeline,
    'Budget range: ' + form.budget,
  ].filter(Boolean).join('\n')
}

// Resolve the wall-clock time at the property, independently of the visitor's device timezone.
// Check both Philadelphia UTC offsets. A skipped or repeated hour needs a different time.
function easternInstant(day, time) {
  const local = day + 'T' + time
  const formatter = new Intl.DateTimeFormat('sv-SE', {
    timeZone: VISIT_TIME_ZONE, year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  })
  const matches = ['-04:00', '-05:00'].map(offset => new Date(local + ':00' + offset))
    .filter(value => !Number.isNaN(value.getTime()) && formatter.format(value).replace(' ', 'T') === local)
  if (matches.length !== 1) throw new Error('Choose another time. This time falls within a daylight-saving clock change.')
  return matches[0]
}

export function meetingStart(day, time, now = new Date()) {
  const start = easternInstant(day, time)
  if (start <= now) throw new Error('Choose a future date and time.')
  return start.toISOString()
}

export function easternDay(instant = new Date()) {
  return new Intl.DateTimeFormat('sv-SE', { timeZone: VISIT_TIME_ZONE, year: 'numeric', month: '2-digit', day: '2-digit' }).format(instant)
}

export function meetingTime(seconds) {
  return new Intl.DateTimeFormat('en-US', { timeZone: VISIT_TIME_ZONE, hour: 'numeric', minute: '2-digit' }).format(new Date(seconds * 1000))
}

export function dayLabel(iso, options = { weekday: 'long', month: 'long', day: 'numeric' }) {
  return new Date(iso + 'T12:00:00Z').toLocaleDateString('en-US', { ...options, timeZone: 'UTC' })
}
