import { todayInTokyo } from '../lambda/find-overdue';

test.each([
  ['2026-12-04T14:59:59Z', '2026-12-04'],
  ['2026-12-04T15:00:00Z', '2026-12-05'],
])('UTC の %s は、日本時間では %s', (utc, expected) => {
  expect(todayInTokyo(new Date(utc))).toBe(expected);
});
