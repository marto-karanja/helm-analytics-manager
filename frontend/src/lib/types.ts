export type TechCategory = 'language' | 'frontend' | 'backend' | 'database' | 'cms' | 'hosting' | 'service' | 'other'

export interface TechItem {
  category: TechCategory
  name: string
  version: string | null
  notes: string | null
}

export interface Project {
  tech_stack: TechItem[]
  id: string
  slug: string
  name: string
  category: string
  url: string
  local_repo: string | null
  operational_signals: string | null
  last_updated: string | null
  goals: string | null
  current_status: string | null
  blockers: string | null
  priority_notes: string | null
  is_pipeline: boolean
  pipeline_task_name: string | null
  gsc_site_url: string | null
  ga4_property_id: string | null
  created_at: string
  updated_at: string
  latest_alert_severity: string | null
  open_task_count: number
}

export interface Task {
  id: string
  project_id: string
  title: string
  status: 'todo' | 'in_progress' | 'done'
  priority: 'low' | 'normal' | 'high'
  created_at: string
  updated_at: string
}

export interface PublishSchedule {
  /** Limits set by the publishing script; null when there are none. */
  gate?: number[] | null
  earliest?: string | null
  /** Articles published per seven-day window, oldest first. */
  weekly?: number[] | null
  days: number[]
  times: string[]
  mode: 'next' | 'dated'
  per_run: number
  queue_ends_on: string | null
}

export interface PipelineSnapshot {
  schedule: PublishSchedule | null
  id: string
  synced_at: string
  total_articles_written: number | null
  backlog_count: number | null
  blocked_count: number | null
  oldest_backlog_age_days: number | null
  last_published_at: string | null
  last_7_runs: { start: string; end: string; exit_code: number | null; failed: boolean }[] | null
  alert_severity: string | null
  alert_messages: { severity: string; message: string }[] | null
}

export interface TrafficTrend {
  recent: number
  prior: number
  pct_change: number | null
}

export interface TrafficSnapshot {
  id: string
  synced_at: string
  configured: boolean
  clicks: TrafficTrend | null
  impressions: TrafficTrend | null
  sessions: TrafficTrend | null
  alert_severity: string | null
  alert_messages: { severity: string; message: string }[] | null
}

export interface TrafficDay {
  metric_date: string
  clicks: number | null
  impressions: number | null
  ctr: number | null
  avg_position: number | null
  sessions: number | null
  engaged_sessions: number | null
}

export interface TrafficData {
  days: TrafficDay[]
  last_collected_at: string | null
}

export interface TrafficOverviewItem {
  project_id: string
  slug: string
  name: string
  url: string
  configured: boolean
  clicks: TrafficTrend | null
  impressions: TrafficTrend | null
  sessions: TrafficTrend | null
  alert_severity: string | null
  alert_messages: { severity: string; message: string }[] | null
  last_collected_at: string | null
  /** Daily clicks, last 28 days, oldest first; null is a missing day. Empty when nothing is stored. */
  clicks_series: (number | null)[]
}

export interface ProjectDetail extends Project {
  traffic_last_collected_at: string | null
  tasks: Task[]
  pipeline_snapshots: PipelineSnapshot[]
  traffic_snapshots: TrafficSnapshot[]
}

export interface ContentPoint {
  at: string
  published: number | null
  queued: number | null
}

export interface ContentItem {
  schedule: PublishSchedule | null
  project_id: string
  slug: string
  name: string
  url: string
  published: number | null
  queued: number | null
  blocked: number | null
  oldest_queued_days: number | null
  last_published_at: string | null
  last_synced_at: string | null
  severity: string | null
  published_per_day: number | null
  days_to_clear_queue: number | null
  history: ContentPoint[]
}

export interface ContentTotals {
  published: number
  queued: number
  blocked: number
  published_per_day: number
  days_to_clear_queue: number | null
  pipelines: number
  pipelines_empty: number
}

export interface ContentDashboard {
  totals: ContentTotals
  items: ContentItem[]
}

export interface SessionMetrics {
  sessions: number
  share: number | null
  engaged_sessions: number
  engagement_rate: number | null
  avg_session_duration_seconds: number | null
}

export type TrafficSources =
  | { available: false; note: string }
  | {
      available: true
      range: { start: string; end: string; days: number }
      data_from: string
      total_sessions: number
      channels: (SessionMetrics & { channel: string })[]
      source_medium: (SessionMetrics & { source_medium: string })[]
      daily_by_channel: Record<string, { date: string; sessions: number }[]>
      countries: (SessionMetrics & { country: string; top_channel: string; low_quality: boolean })[]
      suspected_bot_share: number | null
    }

export interface ScheduleVersion {
  observed_at: string
  days: number[]
  times: string[]
  mode: 'next' | 'dated'
  per_run: number
}

export interface ScheduleChange {
  id: string
  days: number[]
  times: string[]
  status: 'pending' | 'applied' | 'failed' | 'cancelled'
  requested_at: string
  done_at: string | null
  error: string | null
}

export interface ScheduleData {
  current: PublishSchedule | null
  history: ScheduleVersion[]
  changes: ScheduleChange[]
}
