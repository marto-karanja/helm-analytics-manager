import * as React from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { cancelScheduleChange, fetchSchedule, requestScheduleChange } from '@/lib/api'
import { formatSchedule } from '@/lib/schedule'
import type { ScheduleData } from '@/lib/types'

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const date = (iso: string) => new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
const slot = (days: number[], times: string[]) =>
  `${days.length === 7 ? 'Daily' : days.map((d) => DAYS[d]).join(', ')} at ${times.join(', ')}`

export function ScheduleSection({ projectId, readOnly }: { projectId: string; readOnly: boolean }) {
  const [data, setData] = React.useState<ScheduleData | null>(null)
  // null while viewing; the draft while editing.
  const [draft, setDraft] = React.useState<{ days: number[]; time: string } | null>(null)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)

  const load = React.useCallback(async () => {
    try {
      setData(await fetchSchedule(projectId))
    } catch {
      setError('Could not load the schedule.')
    }
  }, [projectId])
  React.useEffect(() => {
    load()
  }, [load])

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError(null)
    try {
      await action()
      setDraft(null)
      await load()
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: unknown } } }).response?.data?.detail
      setError(typeof detail === 'string' ? detail : 'Could not save the change.')
    } finally {
      setBusy(false)
    }
  }

  const current = data?.current
  const pending = data?.changes.find((c) => c.status === 'pending')
  const last = data?.changes[0]
  const allowed = (day: number) => !current?.gate || current.gate.includes(day)
  const peak = Math.max(1, ...(current?.weekly ?? []))

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2">
        <CardTitle className="text-sm">Publishing schedule</CardTitle>
        {!readOnly && current && !draft && (
          <Button size="sm" variant="outline" onClick={() => setDraft({ days: pending?.days ?? current.days, time: (pending?.times ?? current.times)[0] })}>
            Change
          </Button>
        )}
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        {data && !current && <p className="text-muted-foreground">No schedule has been synced for this project.</p>}
        {current && (
          <p>
            {formatSchedule(current)} at {current.times.join(', ')} · {current.per_run} per run
          </p>
        )}
        {pending && (
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="outline">Waiting</Badge>
            <span>
              {slot(pending.days, pending.times)}. Run apply_schedules.bat as administrator on the publishing PC to apply it.
            </span>
            {!readOnly && (
              <Button size="sm" variant="outline" disabled={busy} onClick={() => run(() => cancelScheduleChange(projectId))}>
                Cancel request
              </Button>
            )}
          </div>
        )}
        {last?.status === 'failed' && <p className="text-destructive">The last change failed: {last.error}</p>}

        {draft && current && (
          <form
            className="flex flex-col gap-3"
            onSubmit={(e) => {
              e.preventDefault()
              run(() => requestScheduleChange(projectId, { days: draft.days, times: [draft.time] }))
            }}
          >
            <fieldset className="flex flex-wrap gap-3">
              <legend className="mb-1 text-muted-foreground">Days</legend>
              {DAYS.map((label, day) => (
                <label key={label} className="flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    disabled={!allowed(day)}
                    checked={draft.days.includes(day)}
                    onChange={(e) =>
                      setDraft({ ...draft, days: e.target.checked ? [...draft.days, day] : draft.days.filter((d) => d !== day) })
                    }
                  />
                  {label}
                </label>
              ))}
            </fieldset>
            <label className="flex w-40 flex-col gap-1">
              <span className="text-muted-foreground">Time on the PC</span>
              <Input type="time" required min={current.earliest ?? undefined} value={draft.time} onChange={(e) => setDraft({ ...draft, time: e.target.value })} />
            </label>
            {current.gate && <p className="text-xs text-muted-foreground">The publishing script only allows {current.gate.map((d) => DAYS[d]).join(', ')}.</p>}
            {current.earliest && <p className="text-xs text-muted-foreground">The publishing script skips runs before {current.earliest}.</p>}
            <div className="flex gap-2">
              <Button type="submit" size="sm" disabled={busy || draft.days.length === 0}>
                Request change
              </Button>
              <Button type="button" size="sm" variant="outline" onClick={() => setDraft(null)}>
                Cancel
              </Button>
            </div>
          </form>
        )}
        {error && <p className="text-destructive">{error}</p>}

        {current?.weekly && (
          <div>
            <p className="mb-1 text-muted-foreground">Published per week, last {current.weekly.length} weeks</p>
            <div className="flex items-end gap-1" role="img" aria-label={`Articles published per week, oldest first: ${current.weekly.join(', ')}`}>
              {current.weekly.map((count, i) => (
                <div key={i} className="flex flex-1 flex-col items-center gap-1">
                  <div className="w-full rounded-sm bg-primary" style={{ height: `${(count / peak) * 40}px` }} />
                  <span className="text-xs text-muted-foreground">{count}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        {data && data.history.length > 0 && (
          <div>
            <p className="mb-1 text-muted-foreground">Schedule history</p>
            <ul className="flex flex-col gap-1">
              {data.history.map((v, i) => (
                <li key={v.observed_at}>
                  {slot(v.days, v.times)} ·{' '}
                  <span className="text-muted-foreground">
                    {i === 0 ? `since ${date(v.observed_at)}` : `${date(v.observed_at)} to ${date(data.history[i - 1].observed_at)}`}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
