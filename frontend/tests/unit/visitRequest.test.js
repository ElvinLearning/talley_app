import test from 'node:test'
import assert from 'node:assert/strict'
import { visitCalendarUrl } from '../../src/lib/visitRequest.js'

const form = { name: 'Example & Co', email: 'example@example.test', phone: '', address: '10 Example St #2', project_type: 'Kitchen', scope: 'Review tile & cabinets', timeline: 'Planning ahead', budget: 'Still deciding' }
const now = new Date('2026-01-01T00:00:00Z')

test('property-local dates and answers survive a Google Calendar handoff', () => {
  for (const [day, expected] of [['2027-01-05', '20270105T140000Z/20270105T143000Z'], ['2027-07-05', '20270705T130000Z/20270705T133000Z']]) {
    const params = new URL(visitCalendarUrl(form, day, '09:00', now)).searchParams
    assert.equal(params.get('dates'), expected)
    assert.equal(params.get('add'), 'anthony@aetalleycms.com')
    assert.equal(params.get('location'), form.address)
    assert.ok(params.get('details').includes(form.scope))
  }
})
test('past and ambiguous times cannot become invitations', () => {
  for (const [day, time] of [['2025-11-05', '09:00'], ['2027-03-14', '02:30'], ['2027-11-07', '01:30']]) {
    assert.throws(() => visitCalendarUrl(form, day, time, now))
  }
})
