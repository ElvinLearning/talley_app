import test from 'node:test'
import assert from 'node:assert/strict'
import { meetingStart } from '../../src/lib/visitRequest.js'

const now = new Date('2026-01-01T00:00:00Z')

test('meeting times follow Eastern daylight-saving rules', () => {
  assert.equal(meetingStart('2027-01-05', '09:00', now), '2027-01-05T14:00:00.000Z')
  assert.equal(meetingStart('2027-07-05', '09:00', now), '2027-07-05T13:00:00.000Z')
})
test('past and ambiguous times cannot become invitations', () => {
  for (const [day, time] of [['2025-11-05', '09:00'], ['2027-03-14', '02:30'], ['2027-11-07', '01:30']]) {
    assert.throws(() => meetingStart(day, time, now))
  }
})
