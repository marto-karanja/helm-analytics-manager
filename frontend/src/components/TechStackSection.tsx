import * as React from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { updateProject } from '@/lib/api'
import type { Project, TechCategory, TechItem } from '@/lib/types'

const CATEGORIES: { key: TechCategory; label: string }[] = [
  { key: 'language', label: 'Language' },
  { key: 'frontend', label: 'Frontend' },
  { key: 'backend', label: 'Backend' },
  { key: 'database', label: 'Database' },
  { key: 'cms', label: 'CMS' },
  { key: 'hosting', label: 'Hosting' },
  { key: 'service', label: 'Service' },
  { key: 'other', label: 'Other' },
]

type Draft = { key: number; category: TechCategory; name: string; version: string; notes: string }

let nextKey = 0
const toDraft = (item: TechItem): Draft => ({
  key: nextKey++,
  category: item.category,
  name: item.name,
  version: item.version ?? '',
  notes: item.notes ?? '',
})

interface Props {
  project: Project
  readOnly: boolean
  onSaved: (project: Project) => void
}

export function TechStackSection({ project, readOnly, onSaved }: Props) {
  // null while viewing; a list of rows while editing.
  const [rows, setRows] = React.useState<Draft[] | null>(null)
  const [saving, setSaving] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const stack = project.tech_stack

  const edit = () => {
    setError(null)
    setRows(stack.length ? stack.map(toDraft) : [toDraft({ category: 'language', name: '', version: null, notes: null })])
  }
  const change = (key: number, patch: Partial<Draft>) => setRows((r) => r && r.map((row) => (row.key === key ? { ...row, ...patch } : row)))

  async function save(event: React.FormEvent) {
    event.preventDefault()
    if (!rows) return
    setSaving(true)
    setError(null)
    // Rows left without a name are dropped rather than rejected.
    const tech_stack = rows
      .filter((r) => r.name.trim())
      .map((r) => ({ category: r.category, name: r.name.trim(), version: r.version.trim() || null, notes: r.notes.trim() || null }))
    try {
      onSaved(await updateProject(project.id, { tech_stack }))
      setRows(null)
    } catch {
      setError('Could not save the technology stack.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2">
        <CardTitle className="text-sm">Technology stack</CardTitle>
        {!readOnly && !rows && (
          <Button size="sm" variant="outline" onClick={edit}>
            {stack.length ? 'Edit' : 'Add'}
          </Button>
        )}
      </CardHeader>
      <CardContent>
        {!rows && stack.length === 0 && <p className="text-sm text-muted-foreground">Nothing recorded yet.</p>}
        {!rows && stack.length > 0 && (
          <dl className="flex flex-col gap-2 text-sm">
            {CATEGORIES.filter((c) => stack.some((i) => i.category === c.key)).map((c) => (
              <div key={c.key} className="flex flex-col gap-1 sm:flex-row sm:gap-3">
                <dt className="w-24 shrink-0 text-muted-foreground">{c.label}</dt>
                <dd className="flex flex-wrap gap-2">
                  {stack
                    .filter((i) => i.category === c.key)
                    .map((i, index) => (
                      <span key={index} className="flex flex-wrap items-center gap-1.5">
                        <Badge variant="outline">{i.version ? `${i.name} ${i.version}` : i.name}</Badge>
                        {i.notes && <span className="text-xs text-muted-foreground">{i.notes}</span>}
                      </span>
                    ))}
                </dd>
              </div>
            ))}
          </dl>
        )}
        {rows && (
          <form onSubmit={save} className="flex flex-col gap-3">
            {rows.map((row, index) => (
              <div key={row.key} className="grid grid-cols-2 gap-2 lg:grid-cols-[9rem_1fr_7rem_1.5fr_auto]">
                <Select aria-label={`Category, row ${index + 1}`} value={row.category} onChange={(e) => change(row.key, { category: e.target.value as TechCategory })}>
                  {CATEGORIES.map((c) => (
                    <option key={c.key} value={c.key}>
                      {c.label}
                    </option>
                  ))}
                </Select>
                <Input aria-label={`Technology, row ${index + 1}`} placeholder="Technology" maxLength={80} value={row.name} onChange={(e) => change(row.key, { name: e.target.value })} />
                <Input aria-label={`Version, row ${index + 1}`} placeholder="Version" maxLength={40} value={row.version} onChange={(e) => change(row.key, { version: e.target.value })} />
                <Input aria-label={`Notes, row ${index + 1}`} placeholder="Notes" maxLength={300} value={row.notes} onChange={(e) => change(row.key, { notes: e.target.value })} />
                <Button type="button" size="sm" variant="outline" aria-label={`Remove row ${index + 1}`} onClick={() => setRows(rows.filter((r) => r.key !== row.key))}>
                  <Trash2 size={14} />
                </Button>
              </div>
            ))}
            {error && <p className="text-sm text-destructive">{error}</p>}
            <div className="flex flex-wrap justify-between gap-2">
              <Button type="button" size="sm" variant="outline" disabled={rows.length >= 60} onClick={() => setRows([...rows, toDraft({ category: 'other', name: '', version: null, notes: null })])}>
                <Plus size={14} /> Add row
              </Button>
              <div className="flex gap-2">
                <Button type="button" size="sm" variant="outline" onClick={() => setRows(null)}>
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={saving}>
                  {saving ? 'Saving…' : 'Save'}
                </Button>
              </div>
            </div>
          </form>
        )}
      </CardContent>
    </Card>
  )
}
