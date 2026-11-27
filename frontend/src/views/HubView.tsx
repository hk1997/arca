import { useEffect, useState, type FormEvent } from 'react'
import {
  Activity,
  Bot,
  CalendarClock,
  LineChart,
  Play,
  Plus,
  Repeat,
  ShieldCheck,
  Sparkles,
  Target,
  Users,
  X,
} from 'lucide-react'
import { convertCurrency, formatMoney } from '../data/mockData'
import { useArca } from '../state/arcaStore'

interface HealthInfo {
  status: string
  env: string
  db: string
}

const UPCOMING_MODULES = [
  { name: 'AI Stock Research', tag: 'Phase 2', icon: LineChart, desc: 'Revamped fundamentals, DCF & SEC summaries' },
  { name: 'Morning Briefing', tag: 'Automation', icon: CalendarClock, desc: 'Daily market + cashflow + calendar digest' },
  { name: 'Subscription Radar', tag: 'Automation', icon: Repeat, desc: 'Auto-detect recurring bills & renewals' },
  { name: 'Obsidian & MCP Sync', tag: 'Integration', icon: Sparkles, desc: 'Push wealth notes & research to your vault' },
]

export function HubView() {
  const {
    mode,
    userEmail,
    logout,
    goals,
    automations,
    rules,
    currency,
    toggleAutomation,
    runAutomationNow,
    openQuickAdd,
    createInviteCode,
    createGoal,
  } = useArca()
  const [health, setHealth] = useState<HealthInfo | null>(null)
  const [inviteCode, setInviteCode] = useState<string | null>(null)
  const [addGoalOpen, setAddGoalOpen] = useState(false)
  const [savingGoal, setSavingGoal] = useState(false)
  const [goalError, setGoalError] = useState<string | null>(null)
  const [goalTitle, setGoalTitle] = useState('')
  const [goalTarget, setGoalTarget] = useState('')
  const [goalCurrent, setGoalCurrent] = useState('')
  const [goalDate, setGoalDate] = useState('2028-01-01')

  const handleCreateGoal = async (e: FormEvent) => {
    e.preventDefault()
    if (!goalTitle.trim() || !Number(goalTarget) || savingGoal) return
    setSavingGoal(true)
    setGoalError(null)
    try {
      await createGoal({
        title: goalTitle,
        category: 'Savings',
        targetAmount: Number(goalTarget),
        currentAmount: Number(goalCurrent) || 0,
        targetDate: goalDate,
        linkedLabel: 'Manual',
      })
      setGoalTitle('')
      setGoalTarget('')
      setGoalCurrent('')
      setAddGoalOpen(false)
    } catch (err: unknown) {
      setGoalError(err instanceof Error ? err.message : 'Failed to create goal')
    } finally {
      setSavingGoal(false)
    }
  }

  useEffect(() => {
    let active = true
    fetch('/api/health')
      .then((r) => (r.ok ? (r.json() as Promise<HealthInfo>) : null))
      .then((data) => {
        if (active && data) setHealth(data)
      })
      .catch(() => {})
    return () => {
      active = false
    }
  }, [])

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Hub &amp; Automations</h1>
        <p className="text-xs text-[#687588]">Goals, scheduled AWS workflows &amp; superapp plugins</p>
      </div>

      {/* Financial Goals */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-sm font-semibold">
            <Target className="h-4 w-4 text-[#e5a54b]" />
            Financial Goals
          </h2>
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setAddGoalOpen(true)}
              className="inline-flex items-center gap-1 rounded-lg bg-[#22c58b] px-2.5 py-1 text-xs font-semibold text-[#06130e]"
            >
              <Plus className="h-3.5 w-3.5" />
              New Goal
            </button>
            <button
              type="button"
              onClick={() => openQuickAdd('goal')}
              className="inline-flex items-center gap-1 text-xs font-medium text-[#22c58b] hover:underline"
            >
              Contribute
            </button>
          </div>
        </div>

        {goals.length === 0 ? (
          <div className="rounded-xl border border-dashed border-[#2d3848] bg-[#11151b] p-6 text-center text-xs text-[#687588]">
            No financial goals yet.
          </div>
        ) : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {goals.map((g) => {
            const pct = Math.min(100, Math.round((g.currentGbp / g.targetGbp) * 100))
            return (
              <div key={g.id} className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <p className="text-sm font-semibold text-[#f3f5f7]">{g.title}</p>
                    <p className="text-xs text-[#687588]">
                      Target {g.targetDate.slice(0, 7)} · {g.linkedLabel}
                    </p>
                  </div>
                  <span className="text-xs font-semibold tabular-nums text-[#e5a54b]">{pct}%</span>
                </div>
                <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-[#171d26]">
                  <div className="h-full rounded-full bg-[#e5a54b]" style={{ width: `${pct}%` }} />
                </div>
                <div className="mt-2 flex justify-between text-xs tabular-nums text-[#98a4b5]">
                  <span>{formatMoney(convertCurrency(g.currentGbp, 'GBP', currency), currency)}</span>
                  <span>
                    of {formatMoney(convertCurrency(g.targetGbp, 'GBP', currency), currency)}
                  </span>
                </div>
              </div>
            )
          })}
        </div>
        )}
      </section>

      {/* Scheduled Automations */}
      <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
        <div className="flex items-center gap-2">
          <Bot className="h-4 w-4 text-[#22c58b]" />
          <h2 className="text-sm font-semibold">EventBridge Automations</h2>
        </div>

        <ul className="mt-3 divide-y divide-[#1f2733]">
          {automations.map((job) => (
            <li key={job.id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <p className="text-sm font-medium text-[#f3f5f7]">{job.name}</p>
                <p className="text-xs text-[#98a4b5]">{job.description}</p>
                <p className="mt-0.5 text-[11px] text-[#687588]">
                  {job.schedule} · Last run: {job.lastRun}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => runAutomationNow(job.id)}
                  className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs font-medium text-[#f3f5f7] hover:border-[#2d3848]"
                >
                  <Play className="h-3 w-3 text-[#22c58b]" />
                  Run
                </button>
                <button
                  type="button"
                  role="switch"
                  aria-checked={job.enabled}
                  aria-label={`Toggle ${job.name}`}
                  onClick={() => toggleAutomation(job.id)}
                  className={`relative h-6 w-11 rounded-full transition ${
                    job.enabled ? 'bg-[#22c58b]' : 'bg-[#2d3848]'
                  }`}
                >
                  <span
                    className={`block h-4 w-4 translate-y-0 rounded-full bg-[#090b0e] transition ${
                      job.enabled ? 'translate-x-6' : 'translate-x-1'
                    }`}
                  />
                </button>
              </div>
            </li>
          ))}
        </ul>
      </section>

      {/* Superapp Pluggable Roadmap */}
      <section className="space-y-3">
        <h2 className="text-sm font-semibold">Superapp Plugin Modules</h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {UPCOMING_MODULES.map(({ name, tag, icon: Icon, desc }) => (
            <div
              key={name}
              className="rounded-xl border border-dashed border-[#2d3848] bg-[#11151b]/60 p-4"
            >
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Icon className="h-4 w-4 text-[#98a4b5]" />
                  <span className="text-sm font-medium text-[#f3f5f7]">{name}</span>
                </div>
                <span className="rounded-full bg-[#171d26] px-2 py-0.5 text-[10px] font-medium text-[#98a4b5]">
                  {tag}
                </span>
              </div>
              <p className="mt-1.5 text-xs text-[#687588]">{desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Household, Regex Rules & Live Backend Health */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <Users className="h-4 w-4 text-[#22c58b]" />
            Household &amp; Rules
          </div>
          <p className="mt-2 text-xs text-[#98a4b5]">
            Signed in as <span className="text-[#f3f5f7]">{userEmail}</span> ({mode} mode) ·{' '}
            {rules.length} regex rules
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => void createInviteCode().then(setInviteCode)}
              className="rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs font-medium text-[#f3f5f7] hover:border-[#2d3848]"
            >
              Generate Partner Invite
            </button>
            <button
              type="button"
              onClick={logout}
              className="rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs font-medium text-[#98a4b5] hover:text-[#f3f5f7]"
            >
              Sign Out
            </button>
          </div>
          {inviteCode && (
            <p className="mt-2 font-mono text-xs text-[#22c58b]">Invite Code: {inviteCode}</p>
          )}
          <div className="mt-3 flex flex-wrap gap-1.5">
            {rules.slice(0, 4).map((r) => (
              <span
                key={r.id}
                className="rounded-md bg-[#090b0e] px-2 py-1 font-mono text-[11px] text-[#98a4b5] ring-1 ring-[#1f2733]"
              >
                /{r.pattern}/ → {r.category}
              </span>
            ))}
          </div>
        </section>

        <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <ShieldCheck className="h-4 w-4 text-[#22c58b]" />
            AWS Runtime Status
          </div>
          <div className="mt-3 flex items-center justify-between text-xs">
            <span className="text-[#98a4b5]">API Lambda (/api/health)</span>
            <span className="inline-flex items-center gap-1 font-mono text-[#22c58b]">
              <Activity className="h-3.5 w-3.5" />
              {health ? `${health.status} (${health.env})` : 'mock mode'}
            </span>
          </div>
          <div className="mt-2 flex items-center justify-between text-xs">
            <span className="text-[#98a4b5]">DynamoDB Table</span>
            <span className="font-mono text-[#f3f5f7]">{health?.db ?? 'eu-north-1 ready'}</span>
          </div>
        </section>
      </div>

      {addGoalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Create financial goal"
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 sm:items-center sm:p-4"
        >
          <div className="w-full max-w-sm rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">New Financial Goal</h2>
              <button
                type="button"
                onClick={() => setAddGoalOpen(false)}
                aria-label="Close new goal"
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={(e) => void handleCreateGoal(e)} className="mt-4 space-y-3.5">
              <div>
                <label htmlFor="goal-title" className="block text-xs font-medium text-[#98a4b5]">
                  Goal Title
                </label>
                <input
                  id="goal-title"
                  required
                  placeholder="e.g. Emergency Fund, New Car"
                  value={goalTitle}
                  onChange={(e) => setGoalTitle(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="goal-target" className="block text-xs font-medium text-[#98a4b5]">
                    Target ({currency})
                  </label>
                  <input
                    id="goal-target"
                    type="number"
                    required
                    min="1"
                    value={goalTarget}
                    onChange={(e) => setGoalTarget(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2.5 text-sm tabular-nums text-[#f3f5f7]"
                  />
                </div>
                <div>
                  <label htmlFor="goal-curr" className="block text-xs font-medium text-[#98a4b5]">
                    Saved So Far
                  </label>
                  <input
                    id="goal-curr"
                    type="number"
                    min="0"
                    value={goalCurrent}
                    onChange={(e) => setGoalCurrent(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2.5 text-sm tabular-nums text-[#f3f5f7]"
                  />
                </div>
              </div>
              <div>
                <label htmlFor="goal-date" className="block text-xs font-medium text-[#98a4b5]">
                  Target Date
                </label>
                <input
                  id="goal-date"
                  type="date"
                  value={goalDate}
                  onChange={(e) => setGoalDate(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-sm text-[#f3f5f7]"
                />
              </div>
              {goalError && (
                <p role="alert" className="rounded-lg bg-[#f06464]/15 px-3 py-2 text-xs text-[#f06464]">
                  {goalError}
                </p>
              )}
              <button
                type="submit"
                disabled={savingGoal}
                className="w-full rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] disabled:opacity-60"
              >
                {savingGoal ? 'Creating...' : 'Create Goal'}
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
