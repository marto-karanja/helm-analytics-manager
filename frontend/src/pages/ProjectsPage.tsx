import * as React from 'react'
import { Link } from 'react-router-dom'
import { SeverityBadge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { PageLoading } from '@/components/ui/skeleton'
import { Table, TD, TH, THead, TR } from '@/components/ui/table'
import { fetchProjects } from '@/lib/api'
import type { Project, TechCategory } from '@/lib/types'

const COLUMNS: { label: string; categories: TechCategory[] }[] = [
  { label: 'Languages', categories: ['language'] },
  { label: 'Frontend and backend', categories: ['frontend', 'backend'] },
  { label: 'CMS and database', categories: ['cms', 'database'] },
  { label: 'Hosting', categories: ['hosting'] },
  { label: 'Services and tools', categories: ['service', 'other'] },
]

const names = (project: Project, categories: TechCategory[]) =>
  project.tech_stack.filter((i) => categories.includes(i.category)).map((i) => (i.version ? `${i.name} ${i.version}` : i.name))

export function ProjectsPage() {
  const [projects, setProjects] = React.useState<Project[] | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [filter, setFilter] = React.useState('')

  React.useEffect(() => {
    fetchProjects()
      .then(setProjects)
      .catch(() => setError('Failed to load the projects.'))
  }, [])

  if (error) return <p className="text-sm text-destructive">{error}</p>
  if (!projects) return <PageLoading />

  const needle = filter.trim().toLowerCase()
  const shown = projects.filter((p) => !needle || [p.name, ...p.tech_stack.map((i) => i.name)].some((s) => s.toLowerCase().includes(needle)))

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="text-xl font-semibold">Projects</h1>
        <p className="text-sm text-muted-foreground">Every project and what it is built with. Open a project to edit its stack.</p>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Input className="max-w-xs" aria-label="Filter by project or technology" placeholder="Filter by project or technology" value={filter} onChange={(e) => setFilter(e.target.value)} />
        <p className="text-sm text-muted-foreground">
          {shown.length} of {projects.length} projects
        </p>
      </div>
      <Table>
        <THead>
          <tr>
            <TH sticky>Project</TH>
            {COLUMNS.map((c) => (
              <TH key={c.label}>{c.label}</TH>
            ))}
          </tr>
        </THead>
        <tbody>
          {shown.map((p) => (
            <TR key={p.id} className="align-top">
              <TD sticky className="sm:whitespace-nowrap">
                <div className="w-32 [overflow-wrap:anywhere] sm:w-auto">
                  <Link to={`/projects/${p.id}`} className="font-medium hover:underline">
                    {p.name}
                  </Link>
                  {p.is_pipeline && (
                    <div className="mt-1">
                      <SeverityBadge severity={p.latest_alert_severity} />
                    </div>
                  )}
                </div>
              </TD>
              {COLUMNS.map((c) => (
                <TD key={c.label} className="min-w-40">
                  {names(p, c.categories).join(', ') || '—'}
                </TD>
              ))}
            </TR>
          ))}
        </tbody>
      </Table>
    </div>
  )
}
