import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  AlertTriangle,
  Bot,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  CircleDot,
  Clock,
  ExternalLink,
  GitPullRequest,
  Loader2,
  MessageSquarePlus,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  X,
  XCircle,
} from 'lucide-react'
import { ApiError, apiFetch } from '../lib/api'

export type DevJobStatus =
  | 'queued'
  | 'planning'
  | 'awaiting_approval'
  | 'approved'
  | 'building'
  | 'pr_open'
  | 'needs_revision'
  | 'completed'
  | 'failed'
  | 'cancelled'

export type DevJobMode = 'plan_first' | 'auto_pr'
export type DevJobPriority = 'low' | 'medium' | 'high'
export type DevJobScope = 'backend' | 'frontend' | 'mcp' | 'infra' | 'docs' | 'worker'
export type DevJobAction = 'approve' | 'request_revision' | 'cancel' | 'requeue' | 'complete'

export interface DevJobAuditEntry {
  at: string
  event: string
  status: string
  actor: string
  summary: string
}

export interface DevJobRevisionNote {
  at: string
  author: string
  message: string
}

export interface DevJob {
  id: string
  title: string
  description: string
  rationale?: string
  acceptance_criteria?: string[]
  scope?: DevJobScope[]
  mode: DevJobMode
  priority: DevJobPriority
  status: DevJobStatus
  source?: string
  has_plan?: boolean
  plan_preview?: string
  plan_markdown?: string
  branch_name?: string
  pr_url?: string
  pr_number?: number | null
  issue_url?: string
  issue_number?: number | null
  runner_id?: string
  executor_kind?: string
  blocked_paths?: string[]
  error?: string
  revision_notes?: DevJobRevisionNote[]
  audit_log?: DevJobAuditEntry[]
  created_at: string
  updated_at: string
}

export interface DevWorkerStatus {
  runner_id: string
  executor_kind: string
  target_repo: string
  last_seen_at: string
  age_seconds: number | null
  online: boolean
}

interface DevJobListResponse {
  total: number
  count: number
  worker: DevWorkerStatus | null
  items: DevJob[]
}

const IN_FLIGHT_STATUSES = new Set<DevJobStatus>([
  'queued',
  'planning',
  'approved',
  'building',
  'needs_revision',
])

const DONE_STATUSES = new Set<DevJobStatus>(['completed', 'cancelled'])

const ALL_SCOPES: DevJobScope[] = ['backend', 'frontend', 'mcp', 'infra', 'docs']

const STATUS_META: Record<
  DevJobStatus,
  { label: string; className: string; spinning?: boolean }
> = {
  queued: {
    label: 'Queued',
    className: 'border-[#2d3848] bg-[#171d26] text-[#98a4b5]',
  },
  planning: {
    label: 'Planning',
    className: 'border-[#38bdf8]/35 bg-[#38bdf8]/10 text-[#38bdf8]',
    spinning: true,
  },
  awaiting_approval: {
    label: 'Awaiting Approval',
    className: 'border-[#f59e0b]/40 bg-[#f59e0b]/10 text-[#fbbf24]',
  },
  approved: {
    label: 'Approved',
    className: 'border-[#22c58b]/35 bg-[#22c58b]/10 text-[#22c58b]',
  },
  building: {
    label: 'Building',
    className: 'border-[#38bdf8]/40 bg-[#38bdf8]/15 text-[#7dd3fc]',
    spinning: true,
  },
  pr_open: {
    label: 'PR Open',
    className: 'border-[#22c58b]/45 bg-[#22c58b]/15 text-[#22c58b]',
  },
  needs_revision: {
    label: 'Revision Queued',
    className: 'border-[#f59e0b]/35 bg-[#f59e0b]/10 text-[#f59e0b]',
  },
  completed: {
    label: 'Completed',
    className: 'border-[#22c58b]/25 bg-[#22c58b]/5 text-[#6ee7b7]',
  },
  failed: {
    label: 'Failed',
    className: 'border-[#f06464]/40 bg-[#f06464]/10 text-[#f06464]',
  },
  cancelled: {
    label: 'Cancelled',
    className: 'border-[#2d3848] bg-[#090b0e] text-[#687588]',
  },
}

const MOCK_JOBS: DevJob[] = [
  {
    id: 'feat_demo_plan1',
    title: 'Add recurring bills summary card to Home',
    description: 'Surface upcoming fixed monthly bills due in the next 14 days on HomeView.',
    rationale: 'Avoid missing recurring bill payments.',
    scope: ['backend', 'frontend'],
    mode: 'plan_first',
    priority: 'high',
    status: 'awaiting_approval',
    source: 'gemini',
    has_plan: true,
    plan_markdown:
      '## Implementation Plan\n- Add upcoming-bills selector in `arcaStore.tsx`\n- Render compact 14-day card in `HomeView.tsx`\n- Add Vitest coverage in `App.test.tsx`',
    issue_url: 'https://github.com/hk1997/arca/issues/12',
    issue_number: 12,
    runner_id: 'mac-demo',
    executor_kind: 'agy_local',
    audit_log: [
      {
        at: new Date(Date.now() - 4 * 60_000).toISOString(),
        event: 'created',
        status: 'queued',
        actor: 'owner',
        summary: 'Queued (plan_first) via gemini',
      },
      {
        at: new Date(Date.now() - 2 * 60_000).toISOString(),
        event: 'runner_update',
        status: 'awaiting_approval',
        actor: 'mac-demo',
        summary: 'Implementation plan ready for user approval',
      },
    ],
    created_at: new Date(Date.now() - 4 * 60_000).toISOString(),
    updated_at: new Date(Date.now() - 2 * 60_000).toISOString(),
  },
  {
    id: 'feat_demo_pr2',
    title: 'Batch delete & refund support for expenses',
    description: 'Allow multi-select delete/recategorize and negative refund entries in Spend.',
    scope: ['backend', 'frontend', 'mcp'],
    mode: 'plan_first',
    priority: 'medium',
    status: 'pr_open',
    source: 'gemini',
    has_plan: true,
    plan_markdown: '## Plan\n- Add batch endpoints & MCP parity\n- Add refund toggle in QuickAddSheet',
    branch_name: 'feat/arca-feat_demo_pr2-batch-expenses',
    pr_url: 'https://github.com/hk1997/arca/pull/9',
    pr_number: 9,
    issue_url: 'https://github.com/hk1997/arca/issues/6',
    issue_number: 6,
    created_at: new Date(Date.now() - 35 * 60_000).toISOString(),
    updated_at: new Date(Date.now() - 10 * 60_000).toISOString(),
  },
]

function isSafeGitHubUrl(url?: string): boolean {
  if (!url) return false
  try {
    const parsed = new URL(url)
    return parsed.protocol === 'https:' && parsed.hostname === 'github.com'
  } catch {
    return false
  }
}

function formatRelativeTime(iso?: string): string {
  if (!iso) return ''
  const ms = Date.parse(iso)
  if (!Number.isFinite(ms)) return ''
  const sec = Math.max(0, Math.floor((Date.now() - ms) / 1000))
  if (sec < 60) return `${sec}s ago`
  const min = Math.floor(sec / 60)
  if (min < 60) return `${min}m ago`
  const hr = Math.floor(min / 60)
  if (hr < 24) return `${hr}h ago`
  return `${Math.floor(hr / 24)}d ago`
}

function formatAgeSeconds(ageSeconds: number | null): string {
  if (ageSeconds === null || !Number.isFinite(ageSeconds)) return ''
  if (ageSeconds < 60) return `${ageSeconds}s ago`
  const mins = Math.floor(ageSeconds / 60)
  if (mins < 60) return `${mins}m ago`
  return `${Math.floor(mins / 60)}h ago`
}

export function FeatureJobsCard({ mode }: { mode: string }) {
  const [jobs, setJobs] = useState<DevJob[]>(() => (mode === 'live' ? [] : MOCK_JOBS))
  const [worker, setWorker] = useState<DevWorkerStatus | null>(() =>
    mode === 'live'
      ? null
      : {
          runner_id: 'mac-demo',
          executor_kind: 'agy_local',
          target_repo: 'hk1997/arca',
          last_seen_at: new Date().toISOString(),
          age_seconds: 12,
          online: true,
        },
  )
  const [hiddenForbidden, setHiddenForbidden] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState<'active' | 'done' | 'all'>('active')

  // Expanded job details (lazy-fetched in live mode for full plan & audit log)
  const [expandedId, setExpandedId] = useState<string | null>(null)
  const [detailById, setDetailById] = useState<Record<string, DevJob>>({})
  const [loadingDetailId, setLoadingDetailId] = useState<string | null>(null)
  const [auditOpenId, setAuditOpenId] = useState<string | null>(null)

  // Inline action & revision state
  const [actingId, setActingId] = useState<string | null>(null)
  const [revisionOpenId, setRevisionOpenId] = useState<string | null>(null)
  const [revisionText, setRevisionText] = useState('')

  // Inline new-feature request form
  const [composerOpen, setComposerOpen] = useState(false)
  const [newTitle, setNewTitle] = useState('')
  const [newDescription, setNewDescription] = useState('')
  const [newMode, setNewMode] = useState<DevJobMode>('plan_first')
  const [newPriority, setNewPriority] = useState<DevJobPriority>('medium')
  const [newScopes, setNewScopes] = useState<DevJobScope[]>(['backend', 'frontend'])
  const [submittingNew, setSubmittingNew] = useState(false)

  const loadJobs = useCallback(
    async (silent = false) => {
      if (mode !== 'live') return
      if (!silent) setLoading(true)
      setError('')
      try {
        const res = await apiFetch<DevJobListResponse>('/api/v1/dev/jobs?limit=30')
        setJobs(res.items ?? [])
        setWorker(res.worker ?? null)
        setHiddenForbidden(false)
      } catch (err) {
        if (err instanceof ApiError && err.status === 403) {
          setHiddenForbidden(true)
          return
        }
        setError(err instanceof Error ? err.message : 'Failed to load feature pipeline')
      } finally {
        if (!silent) setLoading(false)
      }
    },
    [mode],
  )

  useEffect(() => {
    if (mode !== 'live') {
      setJobs(MOCK_JOBS)
      setHiddenForbidden(false)
      return
    }
    void loadJobs()
  }, [loadJobs, mode])

  const hasInFlight = useMemo(
    () => jobs.some((j) => IN_FLIGHT_STATUSES.has(j.status)),
    [jobs],
  )

  // Smart polling: poll every 15s ONLY while jobs are actively running in live mode
  useEffect(() => {
    if (mode !== 'live' || !hasInFlight || hiddenForbidden) return
    const timer = window.setInterval(() => {
      void loadJobs(true)
    }, 15_000)
    return () => window.clearInterval(timer)
  }, [hasInFlight, hiddenForbidden, loadJobs, mode])

  const handleToggleExpand = async (job: DevJob) => {
    if (expandedId === job.id) {
      setExpandedId(null)
      return
    }
    setExpandedId(job.id)
    if (mode !== 'live') return
    setLoadingDetailId(job.id)
    try {
      const full = await apiFetch<DevJob>(`/api/v1/dev/jobs/${encodeURIComponent(job.id)}`)
      setDetailById((prev) => ({ ...prev, [job.id]: full }))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load job details')
    } finally {
      setLoadingDetailId(null)
    }
  }

  const handleAction = async (jobId: string, action: DevJobAction, comment = '') => {
    if (actingId) return
    if (action === 'request_revision' && !comment.trim()) {
      setError('Add revision feedback before submitting.')
      return
    }
    setActingId(jobId)
    setError('')
    try {
      if (mode !== 'live') {
        const nextStatusMap: Record<DevJobAction, DevJobStatus> = {
          approve: 'approved',
          request_revision: 'needs_revision',
          cancel: 'cancelled',
          requeue: 'queued',
          complete: 'completed',
        }
        const nextStatus = nextStatusMap[action]
        setJobs((prev) =>
          prev.map((j) =>
            j.id === jobId
              ? {
                  ...j,
                  status: nextStatus,
                  updated_at: new Date().toISOString(),
                  revision_notes: comment.trim()
                    ? [
                        ...(j.revision_notes ?? []),
                        {
                          at: new Date().toISOString(),
                          author: 'you',
                          message: comment.trim(),
                        },
                      ]
                    : j.revision_notes,
                }
              : j,
          ),
        )
      } else {
        const updated = await apiFetch<DevJob>(
          `/api/v1/dev/jobs/${encodeURIComponent(jobId)}/action`,
          {
            method: 'POST',
            body: JSON.stringify({ action, comment: comment.trim() }),
          },
        )
        setDetailById((prev) => ({ ...prev, [jobId]: updated }))
        setJobs((prev) => prev.map((j) => (j.id === jobId ? { ...j, ...updated } : j)))
      }
      if (action === 'request_revision') {
        setRevisionOpenId(null)
        setRevisionText('')
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Action failed')
    } finally {
      setActingId(null)
    }
  }

  const toggleScope = (scope: DevJobScope) => {
    setNewScopes((prev) =>
      prev.includes(scope)
        ? prev.length > 1
          ? prev.filter((s) => s !== scope)
          : prev
        : [...prev, scope],
    )
  }

  const handleCreateFeature = async (e: FormEvent) => {
    e.preventDefault()
    if (!newTitle.trim() || !newDescription.trim() || submittingNew) return
    setSubmittingNew(true)
    setError('')
    try {
      if (mode !== 'live') {
        const now = new Date().toISOString()
        const created: DevJob = {
          id: `feat_mock_${Date.now().toString(36).slice(-5)}`,
          title: newTitle.trim(),
          description: newDescription.trim(),
          scope: newScopes,
          mode: newMode,
          priority: newPriority,
          status: 'queued',
          source: 'web',
          created_at: now,
          updated_at: now,
        }
        setJobs((prev) => [created, ...prev])
      } else {
        const created = await apiFetch<DevJob>('/api/v1/dev/jobs', {
          method: 'POST',
          body: JSON.stringify({
            title: newTitle.trim(),
            description: newDescription.trim(),
            scope: newScopes,
            mode: newMode,
            priority: newPriority,
            source: 'web',
          }),
        })
        setJobs((prev) => [created, ...prev])
        setDetailById((prev) => ({ ...prev, [created.id]: created }))
      }
      setNewTitle('')
      setNewDescription('')
      setComposerOpen(false)
      setFilter('active')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to queue feature request')
    } finally {
      setSubmittingNew(false)
    }
  }

  const counts = useMemo(() => {
    let active = 0
    let done = 0
    let needsAttention = 0
    for (const j of jobs) {
      if (DONE_STATUSES.has(j.status)) done += 1
      else active += 1
      if (j.status === 'awaiting_approval' || j.status === 'pr_open') needsAttention += 1
    }
    return { active, done, all: jobs.length, needsAttention }
  }, [jobs])

  const visibleJobs = useMemo(() => {
    if (filter === 'active') return jobs.filter((j) => !DONE_STATUSES.has(j.status))
    if (filter === 'done') return jobs.filter((j) => DONE_STATUSES.has(j.status))
    return jobs
  }, [filter, jobs])

  if (hiddenForbidden) return null

  return (
    <section
      aria-label="Autonomous Feature Pipeline"
      className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4"
    >
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-2 text-sm font-semibold text-[#f3f5f7]">
            <Bot className="h-4 w-4 text-[#22c58b]" />
            Autonomous Feature Pipeline
            {counts.needsAttention > 0 && (
              <span className="rounded-full border border-[#f59e0b]/40 bg-[#f59e0b]/10 px-2 py-0.5 text-[10px] font-semibold text-[#fbbf24]">
                {counts.needsAttention} needs review
              </span>
            )}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-[#687588]">
            {worker ? (
              <span className="inline-flex items-center gap-1.5">
                <span
                  className={`h-2 w-2 rounded-full ${
                    worker.online ? 'bg-[#22c58b]' : 'bg-[#687588]'
                  }`}
                />
                <span className={worker.online ? 'text-[#22c58b]' : 'text-[#98a4b5]'}>
                  {worker.online ? 'Mac Worker Online' : 'Worker Asleep'}
                </span>
                <span>
                  · {worker.runner_id || worker.executor_kind}
                  {worker.age_seconds !== null ? ` · ${formatAgeSeconds(worker.age_seconds)}` : ''}
                </span>
              </span>
            ) : (
              <span>No worker heartbeat recorded yet</span>
            )}
            {hasInFlight && mode === 'live' && (
              <span className="inline-flex items-center gap-1 text-[#38bdf8]">
                <Loader2 className="h-3 w-3 animate-spin" />
                Live sync
              </span>
            )}
          </div>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => void loadJobs()}
            disabled={loading || mode !== 'live'}
            aria-label="Refresh feature jobs"
            className="rounded-lg border border-[#1f2733] bg-[#090b0e] p-1.5 text-[#98a4b5] hover:border-[#2d3848] hover:text-[#f3f5f7] disabled:opacity-40"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          </button>
          <button
            type="button"
            onClick={() => setComposerOpen((v) => !v)}
            className="inline-flex items-center gap-1 rounded-lg bg-[#22c58b] px-2.5 py-1.5 text-xs font-semibold text-[#06130e] hover:bg-[#1eb37d]"
          >
            {composerOpen ? <X className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
            {composerOpen ? 'Close' : 'Request Feature'}
          </button>
        </div>
      </div>

      {/* Inline New Feature Request Composer */}
      {composerOpen && (
        <form
          onSubmit={(e) => void handleCreateFeature(e)}
          className="mt-3 space-y-2.5 rounded-xl border border-[#22c58b]/30 bg-[#090b0e] p-3"
        >
          <div>
            <label htmlFor="feat-title" className="block text-[11px] font-medium text-[#98a4b5]">
              Feature Title
            </label>
            <input
              id="feat-title"
              required
              minLength={3}
              maxLength={180}
              placeholder="e.g. Add dividend calendar chart to Invest"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-3 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
            />
          </div>

          <div>
            <label htmlFor="feat-desc" className="block text-[11px] font-medium text-[#98a4b5]">
              Requirements &amp; Behavior
            </label>
            <textarea
              id="feat-desc"
              required
              minLength={5}
              rows={3}
              placeholder="Describe what should be built and any acceptance criteria..."
              value={newDescription}
              onChange={(e) => setNewDescription(e.target.value)}
              className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-3 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {ALL_SCOPES.map((sc) => {
                const active = newScopes.includes(sc)
                return (
                  <button
                    key={sc}
                    type="button"
                    onClick={() => toggleScope(sc)}
                    className={`rounded-md px-2 py-0.5 text-[11px] font-medium transition ${
                      active
                        ? 'border border-[#22c58b]/40 bg-[#22c58b]/15 text-[#22c58b]'
                        : 'border border-[#1f2733] bg-[#11151b] text-[#687588] hover:text-[#98a4b5]'
                    }`}
                  >
                    {sc}
                  </button>
                )
              })}
            </div>

            <div className="flex items-center gap-2">
              <select
                aria-label="Execution mode"
                value={newMode}
                onChange={(e) => setNewMode(e.target.value as DevJobMode)}
                className="rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1 text-[11px] text-[#f3f5f7]"
              >
                <option value="plan_first">Plan First</option>
                <option value="auto_pr">Auto PR</option>
              </select>
              <select
                aria-label="Priority"
                value={newPriority}
                onChange={(e) => setNewPriority(e.target.value as DevJobPriority)}
                className="rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1 text-[11px] text-[#f3f5f7]"
              >
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
              </select>
              <button
                type="submit"
                disabled={submittingNew}
                className="inline-flex items-center gap-1 rounded-lg bg-[#22c58b] px-3 py-1 text-xs font-semibold text-[#06130e] disabled:opacity-40"
              >
                <Sparkles className="h-3 w-3" />
                {submittingNew ? 'Queueing...' : 'Queue Job'}
              </button>
            </div>
          </div>
        </form>
      )}

      {/* Filter Pills */}
      <div className="mt-3 flex items-center gap-1.5">
        {(
          [
            ['active', `Active (${counts.active})`],
            ['done', `Done (${counts.done})`],
            ['all', `All (${counts.all})`],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setFilter(key)}
            className={`rounded-lg px-2.5 py-1 text-[11px] font-medium transition ${
              filter === key
                ? 'bg-[#171d26] text-[#f3f5f7] ring-1 ring-[#2d3848]'
                : 'text-[#687588] hover:text-[#98a4b5]'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {error && (
        <div className="mt-2.5 flex items-center gap-2 rounded-lg border border-[#f06464]/35 bg-[#f06464]/10 px-3 py-2 text-xs text-[#f06464]">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          <span className="min-w-0 break-words">{error}</span>
        </div>
      )}

      {/* Jobs List */}
      {visibleJobs.length === 0 ? (
        <p className="mt-3 rounded-lg border border-dashed border-[#1f2733] bg-[#090b0e]/60 px-3 py-4 text-center text-xs text-[#687588]">
          {loading
            ? 'Loading feature jobs...'
            : filter === 'active'
              ? 'No active feature jobs. Ask Gemini App or tap "Request Feature" to queue one.'
              : 'No feature jobs in this view yet.'}
        </p>
      ) : (
        <ul className="mt-3 space-y-2">
          {visibleJobs.map((summaryJob) => {
            const job = detailById[summaryJob.id]
              ? { ...summaryJob, ...detailById[summaryJob.id] }
              : summaryJob
            const meta = STATUS_META[job.status] ?? STATUS_META.queued
            const isExpanded = expandedId === job.id
            const isActing = actingId === job.id
            const planText = job.plan_markdown || job.plan_preview || ''

            return (
              <li
                key={job.id}
                className="overflow-hidden rounded-xl border border-[#1f2733] bg-[#090b0e]"
              >
                <div className="p-3">
                  <div className="flex items-start justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => void handleToggleExpand(job)}
                      aria-expanded={isExpanded}
                      className="min-w-0 flex-1 text-left"
                    >
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${meta.className}`}
                        >
                          {meta.spinning && <Loader2 className="h-2.5 w-2.5 animate-spin" />}
                          {meta.label}
                        </span>
                        <span className="font-mono text-[10px] text-[#687588]">{job.id}</span>
                        <span className="text-[10px] text-[#687588]">
                          · {formatRelativeTime(job.updated_at || job.created_at)}
                        </span>
                      </div>
                      <p className="mt-1.5 text-xs font-semibold text-[#f3f5f7]">{job.title}</p>
                      <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[10px] text-[#687588]">
                        <span className="rounded bg-[#11151b] px-1.5 py-0.5 text-[#98a4b5]">
                          {job.mode === 'auto_pr' ? 'auto_pr' : 'plan_first'}
                        </span>
                        {(job.scope ?? []).map((s) => (
                          <span key={s} className="rounded bg-[#11151b] px-1.5 py-0.5">
                            {s}
                          </span>
                        ))}
                      </div>
                    </button>

                    <div className="flex shrink-0 items-center gap-1">
                      {isSafeGitHubUrl(job.issue_url) && (
                        <a
                          href={job.issue_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 rounded-md border border-[#1f2733] bg-[#11151b] px-2 py-1 text-[10px] font-medium text-[#98a4b5] hover:border-[#2d3848] hover:text-[#f3f5f7]"
                        >
                          <CircleDot className="h-3 w-3 text-[#22c58b]" />
                          #{job.issue_number ?? 'Issue'}
                        </a>
                      )}
                      {isSafeGitHubUrl(job.pr_url) && (
                        <a
                          href={job.pr_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 rounded-md border border-[#22c58b]/35 bg-[#22c58b]/10 px-2 py-1 text-[10px] font-semibold text-[#22c58b] hover:bg-[#22c58b]/20"
                        >
                          <GitPullRequest className="h-3 w-3" />
                          PR #{job.pr_number ?? ''}
                          <ExternalLink className="h-2.5 w-2.5" />
                        </a>
                      )}
                      <button
                        type="button"
                        onClick={() => void handleToggleExpand(job)}
                        aria-label={isExpanded ? 'Collapse job details' : 'Expand job details'}
                        className="rounded-md p-1 text-[#687588] hover:bg-[#171d26] hover:text-[#f3f5f7]"
                      >
                        {isExpanded ? (
                          <ChevronUp className="h-4 w-4" />
                        ) : (
                          <ChevronDown className="h-4 w-4" />
                        )}
                      </button>
                    </div>
                  </div>
                </div>

                {/* Expanded Detail Drawer */}
                {isExpanded && (
                  <div className="space-y-3 border-t border-[#1f2733] bg-[#0c0f14] p-3 text-xs">
                    {loadingDetailId === job.id && (
                      <div className="flex items-center gap-1.5 text-[11px] text-[#687588]">
                        <Loader2 className="h-3 w-3 animate-spin" />
                        Loading full plan &amp; timeline...
                      </div>
                    )}

                    <p className="whitespace-pre-wrap text-[11px] leading-relaxed text-[#98a4b5]">
                      {job.description}
                    </p>

                    {job.error && (
                      <div className="rounded-lg border border-[#f06464]/35 bg-[#f06464]/10 p-2.5 text-[11px] text-[#fca5a5]">
                        <div className="flex items-center gap-1.5 font-semibold text-[#f06464]">
                          <ShieldAlert className="h-3.5 w-3.5" />
                          Execution Error
                        </div>
                        <p className="mt-1 whitespace-pre-wrap font-mono text-[10px]">
                          {job.error}
                        </p>
                      </div>
                    )}

                    {job.blocked_paths && job.blocked_paths.length > 0 && (
                      <div className="rounded-lg border border-[#f59e0b]/35 bg-[#f59e0b]/10 p-2.5 text-[11px] text-[#fde68a]">
                        <span className="font-semibold">Blocked Protected Paths: </span>
                        <span className="font-mono">{job.blocked_paths.join(', ')}</span>
                      </div>
                    )}

                    {planText && (
                      <div>
                        <p className="text-[11px] font-semibold text-[#f3f5f7]">
                          Implementation Plan
                        </p>
                        <pre className="mt-1 max-h-60 overflow-auto whitespace-pre-wrap rounded-lg border border-[#1f2733] bg-[#090b0e] p-2.5 font-mono text-[10px] leading-relaxed text-[#cbd5e1]">
                          {planText}
                        </pre>
                      </div>
                    )}

                    {job.revision_notes && job.revision_notes.length > 0 && (
                      <div>
                        <p className="text-[11px] font-semibold text-[#f3f5f7]">Revision Notes</p>
                        <ul className="mt-1 space-y-1">
                          {job.revision_notes.map((n, idx) => (
                            <li
                              key={`${n.at}-${idx}`}
                              className="rounded-md border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-[11px] text-[#cbd5e1]"
                            >
                              {n.message}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {/* Action Bar */}
                    {!DONE_STATUSES.has(job.status) && (
                      <div className="flex flex-wrap items-center gap-2 pt-1">
                        {(job.status === 'awaiting_approval' ||
                          job.status === 'queued' ||
                          job.status === 'failed') && (
                          <button
                            type="button"
                            disabled={isActing}
                            onClick={() => void handleAction(job.id, 'approve')}
                            className="inline-flex items-center gap-1 rounded-lg bg-[#22c58b] px-2.5 py-1.5 text-[11px] font-semibold text-[#06130e] hover:bg-[#1eb37d] disabled:opacity-40"
                          >
                            <Check className="h-3.5 w-3.5" />
                            {job.status === 'failed' ? 'Retry Build' : 'Approve & Build'}
                          </button>
                        )}

                        {(job.status === 'awaiting_approval' ||
                          job.status === 'pr_open' ||
                          job.status === 'failed' ||
                          job.status === 'approved') && (
                          <button
                            type="button"
                            disabled={isActing}
                            onClick={() => {
                              setRevisionOpenId((prev) => (prev === job.id ? null : job.id))
                              setRevisionText('')
                            }}
                            className="inline-flex items-center gap-1 rounded-lg border border-[#38bdf8]/35 bg-[#38bdf8]/10 px-2.5 py-1.5 text-[11px] font-medium text-[#7dd3fc] hover:bg-[#38bdf8]/20 disabled:opacity-40"
                          >
                            <MessageSquarePlus className="h-3.5 w-3.5" />
                            Request Revision
                          </button>
                        )}

                        {job.status === 'pr_open' && (
                          <button
                            type="button"
                            disabled={isActing}
                            onClick={() => void handleAction(job.id, 'complete')}
                            className="inline-flex items-center gap-1 rounded-lg border border-[#22c58b]/35 bg-[#22c58b]/10 px-2.5 py-1.5 text-[11px] font-medium text-[#22c58b] hover:bg-[#22c58b]/20 disabled:opacity-40"
                          >
                            <CheckCircle2 className="h-3.5 w-3.5" />
                            Mark Completed
                          </button>
                        )}

                        {job.status === 'failed' && (
                          <button
                            type="button"
                            disabled={isActing}
                            onClick={() => void handleAction(job.id, 'requeue')}
                            className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-[11px] font-medium text-[#98a4b5] hover:text-[#f3f5f7] disabled:opacity-40"
                          >
                            <RotateCcw className="h-3.5 w-3.5" />
                            Requeue Fresh
                          </button>
                        )}

                        <button
                          type="button"
                          disabled={isActing}
                          onClick={() => void handleAction(job.id, 'cancel')}
                          className="inline-flex items-center gap-1 rounded-lg border border-[#f06464]/35 bg-[#f06464]/10 px-2.5 py-1.5 text-[11px] font-medium text-[#f06464] hover:bg-[#f06464]/20 disabled:opacity-40"
                        >
                          <XCircle className="h-3.5 w-3.5" />
                          Cancel
                        </button>
                      </div>
                    )}

                    {/* Inline Revision Feedback Box */}
                    {revisionOpenId === job.id && (
                      <div className="flex gap-2">
                        <input
                          aria-label="Revision feedback"
                          placeholder="Describe changes to the plan or PR..."
                          value={revisionText}
                          onChange={(e) => setRevisionText(e.target.value)}
                          className="flex-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#38bdf8]"
                        />
                        <button
                          type="button"
                          disabled={isActing || !revisionText.trim()}
                          onClick={() =>
                            void handleAction(job.id, 'request_revision', revisionText)
                          }
                          className="rounded-lg bg-[#38bdf8] px-3 py-1.5 text-xs font-semibold text-[#06131c] disabled:opacity-40"
                        >
                          Send
                        </button>
                      </div>
                    )}

                    {/* Collapsible Audit Timeline */}
                    {job.audit_log && job.audit_log.length > 0 && (
                      <div>
                        <button
                          type="button"
                          onClick={() =>
                            setAuditOpenId((prev) => (prev === job.id ? null : job.id))
                          }
                          className="inline-flex items-center gap-1 text-[11px] font-medium text-[#687588] hover:text-[#98a4b5]"
                        >
                          <Clock className="h-3 w-3" />
                          Audit Timeline ({job.audit_log.length})
                          {auditOpenId === job.id ? (
                            <ChevronUp className="h-3 w-3" />
                          ) : (
                            <ChevronDown className="h-3 w-3" />
                          )}
                        </button>
                        {auditOpenId === job.id && (
                          <ul className="mt-1.5 space-y-1 border-l border-[#1f2733] pl-2.5 text-[10px]">
                            {[...job.audit_log].reverse().map((ev, idx) => (
                              <li key={`${ev.at}-${idx}`} className="text-[#98a4b5]">
                                <span className="font-mono text-[#687588]">
                                  {formatRelativeTime(ev.at)}
                                </span>{' '}
                                <span className="font-semibold text-[#f3f5f7]">{ev.event}</span>
                                {ev.summary ? ` — ${ev.summary}` : ''}
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
