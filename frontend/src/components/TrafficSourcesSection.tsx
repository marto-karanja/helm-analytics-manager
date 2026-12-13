import * as React from 'react'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { PageLoading } from '@/components/ui/skeleton'
import { fetchTrafficSources } from '@/lib/api'
import { AXIS_LINE, AXIS_TICK, CHART, TOOLTIP_PROPS } from '@/lib/chartTheme'
import { formatDay, formatNumber } from '@/lib/traffic'
import type { SessionMetrics, TrafficSources } from '@/lib/types'

const RANGES = [
  { days: 28, label: '28 days' },
  { days: 90, label: '90 days' },
  { days: 180, label: '6 months' },
] as const

// A channel keeps its colour whatever its rank or the range. Everything not named here is drawn as "Other".
const CHANNELS = [
  { name: 'Organic Search', color: CHART.indigo },
  { name: 'Direct', color: CHART.teal },
  { name: 'Referral', color: CHART.orange },
  { name: 'Organic Social', color: CHART.pink },
  { name: 'Unassigned', color: CHART.olive },
]
const OTHER = { name: 'Other', color: 'var(--color-muted-foreground)' }

type Available = Extract<TrafficSources, { available: true }>

const percent = (value: number | null) => (value === null ? '—' : `${(value * 100).toFixed(value < 0.1 ? 1 : 0)}%`)

function dailyRows({ range, data_from, daily_by_channel }: Available) {
  const rows = new Map<string, Record<string, number | string>>()
  // Every collected day gets a row, so a day without sessions reads as zero instead of being joined across.
  const first = data_from > range.start ? data_from : range.start
  for (let t = Date.parse(first); t <= Date.parse(range.end); t += 86_400_000) {
    const date = new Date(t).toISOString().slice(0, 10)
    rows.set(date, { date, ...Object.fromEntries([...CHANNELS, OTHER].map((c) => [c.name, 0])) })
  }
  for (const [channel, points] of Object.entries(daily_by_channel)) {
    const key = CHANNELS.some((c) => c.name === channel) ? channel : OTHER.name
    for (const point of points) {
      const row = rows.get(point.date)
      if (row) row[key] = (row[key] as number) + point.sessions
    }
  }
  return [...rows.values()]
}

function ChannelChart({ data }: { data: Available }) {
  const rows = dailyRows(data)
  const shown = [...CHANNELS, OTHER].filter((s) => rows.some((r) => (r[s.name] as number) > 0))
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm">Sessions per day by channel</CardTitle>
        <ul className="flex flex-wrap gap-x-4 gap-y-1 pt-1 text-xs text-muted-foreground">
          {shown.map((s) => (
            <li key={s.name} className="flex items-center gap-1.5">
              <span className="size-2.5 rounded-sm" style={{ background: s.color }} aria-hidden="true" />
              {s.name}
            </li>
          ))}
        </ul>
      </CardHeader>
      <CardContent>
        <ResponsiveContainer width="100%" height={240}>
          <AreaChart data={rows} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <CartesianGrid strokeDasharray="3 3" className="stroke-border" />
            <XAxis dataKey="date" tickFormatter={formatDay} tick={AXIS_TICK} stroke={AXIS_LINE} minTickGap={32} />
            <YAxis tick={AXIS_TICK} stroke={AXIS_LINE} allowDecimals={false} width={48} />
            <Tooltip {...TOOLTIP_PROPS} labelFormatter={(label) => formatDay(String(label))} />
            {shown.map((s) => (
              <Area
                key={s.name}
                name={s.name}
                dataKey={s.name}
                stackId="channels"
                type="linear"
                fill={s.color}
                fillOpacity={0.85}
                stroke="var(--color-card)"
                strokeWidth={1}
                isAnimationActive={false}
              />
            ))}
          </AreaChart>
        </ResponsiveContainer>
      </CardContent>
    </Card>
  )
}

interface Row extends SessionMetrics {
  label: string
  color?: string
  note?: string
  flagged?: boolean
}

/** A ranked table whose share column doubles as the bar chart. */
function Breakdown({ title, heading, rows }: { title: string; heading: string; rows: Row[] }) {
  const max = Math.max(...rows.map((r) => r.sessions), 1)
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm">{title}</CardTitle>
      </CardHeader>
      <CardContent>
        {rows.length === 0 ? (
          <p className="py-4 text-sm text-muted-foreground">No rows in this range.</p>
        ) : (
          <div className="max-h-96 overflow-auto" tabIndex={0} role="region" aria-label={title}>
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-card text-left text-muted-foreground">
                <tr>
                  <th className="py-2 pr-3 font-medium">{heading}</th>
                  <th className="px-3 py-2 text-right font-medium">Sessions</th>
                  <th className="px-3 py-2 text-right font-medium">Share</th>
                  <th className="py-2 pl-3 text-right font-medium">Engaged</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.label} className="border-t border-border align-top">
                    <td className="py-1.5 pr-3">
                      <span className="flex flex-wrap items-center gap-2">
                        <span className={r.label.length > 30 ? 'break-all' : undefined}>{r.label}</span>
                        {r.flagged && <Badge variant="yellow">Low quality</Badge>}
                      </span>
                      {r.note && <span className="block text-xs text-muted-foreground">{r.note}</span>}
                      <span className="mt-1 block h-1.5" aria-hidden="true">
                        <span
                          className="block h-full rounded-r"
                          style={{ width: `${(r.sessions / max) * 100}%`, background: r.color ?? CHART.indigo }}
                        />
                      </span>
                    </td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{formatNumber(r.sessions)}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{percent(r.share)}</td>
                    <td className="py-1.5 pl-3 text-right tabular-nums">{percent(r.engagement_rate)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

export function TrafficSourcesSection({ projectId }: { projectId: string }) {
  const [days, setDays] = React.useState<number>(28)
  const [data, setData] = React.useState<TrafficSources | null>(null)
  const [error, setError] = React.useState<string | null>(null)

  React.useEffect(() => {
    let cancelled = false
    setError(null)
    fetchTrafficSources(projectId, days)
      .then((result) => !cancelled && setData(result))
      .catch(() => !cancelled && setError('Failed to load traffic sources.'))
    return () => {
      cancelled = true
    }
  }, [projectId, days])

  return (
    <section id="sources" className="flex scroll-mt-6 flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold">Sources and countries</h2>
        <div className="flex gap-1" role="group" aria-label="Sources date range">
          {RANGES.map((r) => (
            <Button key={r.days} size="sm" variant={days === r.days ? 'default' : 'outline'} aria-pressed={days === r.days} onClick={() => setDays(r.days)}>
              {r.label}
            </Button>
          ))}
        </div>
      </div>

      {error && <p className="text-sm text-destructive">{error}</p>}
      {!data && !error && <PageLoading />}
      {data && !data.available && (
        <Card>
          <CardContent className="p-4 text-sm text-muted-foreground">{data.note}</CardContent>
        </Card>
      )}
      {data?.available && (
        <>
          <p className="text-xs text-muted-foreground">
            Google Analytics 4, {formatNumber(data.total_sessions)} sessions to {formatDay(data.range.end)}.
            {data.data_from > data.range.start && ` Breakdown data starts ${formatDay(data.data_from)}.`}
            {data.suspected_bot_share !== null &&
              ` Suspected bot share: ${percent(data.suspected_bot_share)} (a heuristic based on low engagement, not proof).`}
          </p>
          <ChannelChart data={data} />
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Breakdown
              title="Channels"
              heading="Channel"
              rows={data.channels.map((c) => ({ ...c, label: c.channel, color: (CHANNELS.find((k) => k.name === c.channel) ?? OTHER).color }))}
            />
            <Breakdown title="Source / medium (top 20)" heading="Source / medium" rows={data.source_medium.map((s) => ({ ...s, label: s.source_medium }))} />
          </div>
          <Breakdown
            title="Countries (top 25)"
            heading="Country"
            rows={data.countries.map((c) => ({ ...c, label: c.country, note: `Mostly ${c.top_channel}`, flagged: c.low_quality }))}
          />
        </>
      )}
    </section>
  )
}
