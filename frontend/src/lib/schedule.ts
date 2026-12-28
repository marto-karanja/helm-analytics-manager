import type { PublishSchedule } from './types'

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

/** "Daily", "Mon, Wed, Fri", with "when due" for pipelines that wait for each article's date. */
export function formatSchedule(schedule: PublishSchedule | null | undefined): string {
  if (!schedule) return '—'
  const days = schedule.days.length === 7 ? 'Daily' : schedule.days.map((d) => DAYS[d]).join(', ')
  return schedule.mode === 'dated' ? `${days}, when due` : days
}
