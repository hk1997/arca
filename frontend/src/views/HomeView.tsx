import { useMemo, useState } from 'react'
import {
  ArrowDownRight,
  ArrowUpRight,
  Bot,
  Brain,
  Camera,
  CheckCircle2,
  ChevronRight,
  Circle,
  Dumbbell,
  Flame,
  Link2,
  PauseCircle,
  Plus,
  Repeat,
  Sparkles,
} from 'lucide-react'
import { SparklineChart } from '../components/SparklineChart'
import { NET_WORTH_SERIES, convertCurrency, formatMoney } from '../data/mockData'
import { useArca } from '../state/arcaStore'

type RangeKey = keyof typeof NET_WORTH_SERIES

const RANGE_DAYS: Record<RangeKey, number> = {
  '1M': 31,
  '3M': 92,
  '1Y': 366,
  ALL: 99999,
}

export function HomeView() {
  const {
    mode,
    currency,
    scope,
    accounts,
    equitiesTotalInCurrency,
    netWorthInCurrency,
    assetsInCurrency,
    liabilitiesInCurrency,
    netWorthHistory,
    expenses,
    goals,
    automations,
    brainItems,
    brainWorkoutStats,
    patchBrainItem,
    openQuickAdd,
    setActiveTab,
    runAutomationNow,
    backfillNetWorthHistory,
  } = useArca()

  const todayIso = new Date().toISOString().slice(0, 10)
  const topOpenTodos = useMemo(() => {
    const prioRank: Record<string, number> = { high: 0, medium: 1, low: 2 }
    return brainItems
      .filter((i) => i.type === 'todo' && i.status === 'open')
      .sort((a, b) => {
        const da = a.date || '9999-12-31'
        const db = b.date || '9999-12-31'
        if (da !== db) return da.localeCompare(db)
        const pa = prioRank[String(a.metadata?.priority || 'medium')] ?? 1
        const pb = prioRank[String(b.metadata?.priority || 'medium')] ?? 1
        return pa - pb
      })
      .slice(0, 4)
  }, [brainItems])

  const last7DaysActivity = useMemo(() => {
    const workoutDateSet = new Set(
      brainItems
        .filter((i) => i.type === 'workout' && i.status !== 'archived' && i.date)
        .map((i) => String(i.date).slice(0, 10)),
    )
    const days: Array<{ iso: string; label: string; active: boolean }> = []
    const now = new Date()
    for (let i = 6; i >= 0; i -= 1) {
      const d = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() - i))
      const iso = d.toISOString().slice(0, 10)
      const label = d.toLocaleDateString('en-GB', { weekday: 'narrow', timeZone: 'UTC' })
      days.push({ iso, label, active: workoutDateSet.has(iso) })
    }
    return days
  }, [brainItems])

  const cashTotal = accounts
    .filter((a) => a.classification === 'asset' && a.accountClass === 'cash')
    .reduce((sum, a) => sum + convertCurrency(a.balance, a.currency, currency), 0)
  const propertyTotal = accounts
    .filter((a) => a.classification === 'asset' && a.accountClass === 'property')
    .reduce((sum, a) => sum + convertCurrency(a.balance, a.currency, currency), 0)
  const goldTotal = accounts
    .filter((a) => a.classification === 'asset' && a.accountClass === 'gold')
    .reduce((sum, a) => sum + convertCurrency(a.balance, a.currency, currency), 0)
  const pensionTotal = accounts
    .filter((a) => a.classification === 'asset' && a.accountClass === 'pension')
    .reduce((sum, a) => sum + convertCurrency(a.balance, a.currency, currency), 0)
  const otherAssetsTotal = Math.max(0, assetsInCurrency - equitiesTotalInCurrency - cashTotal)
  const thirdTileParts = [
    propertyTotal > 0 ? 'Property' : null,
    goldTotal > 0 ? 'Gold' : null,
    pensionTotal > 0 ? 'Pension' : null,
  ].filter(Boolean)
  const thirdTileLabel = thirdTileParts.length > 0 ? thirdTileParts.join(' & ') : 'Other Assets'

  const [range, setRange] = useState<RangeKey>('3M')

  const chartData = useMemo(() => {
    if (mode !== 'live') {
      const series = NET_WORTH_SERIES[range]
      const scaleFactor = scope === 'household' ? 1 : 0.82
      const values = series.valuesGbp.map((v) => convertCurrency(v * scaleFactor, 'GBP', currency))
      return { labels: series.labels, values, hasTrend: values.length >= 2 }
    }

    const cutoffMs = Date.now() - RANGE_DAYS[range] * 86_400_000
    const filtered = netWorthHistory.filter((pt) => {
      if (range === 'ALL') return true
      const ts = Date.parse(pt.date)
      return !Number.isFinite(ts) || ts >= cutoffMs
    })
    const points = filtered.length >= 2 ? filtered : netWorthHistory
    if (points.length < 2) {
      return { labels: [], values: [], hasTrend: false }
    }
    const lastHhGbp = points[points.length - 1]?.netWorthGbp || 0
    const currentGbp = convertCurrency(netWorthInCurrency, currency, 'GBP')
    const soloScale =
      scope === 'solo' && lastHhGbp > 0 ? currentGbp / lastHhGbp : 1
    const labels = points.map((p) => {
      const d = new Date(p.date)
      return Number.isFinite(d.getTime())
        ? d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
        : p.date
    })
    const values = points.map((p, idx) =>
      idx === points.length - 1
        ? netWorthInCurrency
        : convertCurrency(p.netWorthGbp * soloScale, 'GBP', currency),
    )
    return { labels, values, hasTrend: true }
  }, [mode, range, scope, currency, netWorthHistory, netWorthInCurrency])

  const delta = chartData.hasTrend
    ? chartData.values[chartData.values.length - 1] - chartData.values[0]
    : 0
  const deltaPct =
    chartData.hasTrend && chartData.values[0] > 0 ? (delta / chartData.values[0]) * 100 : 0

  const latestMonth =
    [...new Set(expenses.map((e) => e.month).filter(Boolean))].sort().at(-1) ??
    new Date().toISOString().slice(0, 7)
  const monthExpenses = expenses.filter((e) => e.month === latestMonth)
  const latestMonthLabel = (() => {
    const [y, m] = latestMonth.split('-').map(Number)
    return y && m
      ? new Date(y, m - 1, 1).toLocaleDateString('en-GB', { month: 'long' })
      : 'Monthly'
  })()
  const totalSpend = convertCurrency(
    monthExpenses.reduce((sum, e) => sum + e.amountGbp, 0),
    'GBP',
    currency,
  )
  const jointSpend = convertCurrency(
    monthExpenses.filter((e) => e.isJoint).reduce((sum, e) => sum + e.amountGbp, 0),
    'GBP',
    currency,
  )
  const rawJointPct = totalSpend > 0 ? Math.round((jointSpend / totalSpend) * 100) : 0
  const jointPct = Math.max(0, Math.min(100, rawJointPct))
  const personalPct = totalSpend > 0 ? Math.max(0, Math.min(100, 100 - jointPct)) : 0
  const uncategorizedCount = expenses.filter((e) => e.uncategorized).length
  const topGoal = goals[0] ?? null
  const topGoalCurrentGbp = topGoal ? (topGoal.effectiveCurrentGbp ?? topGoal.currentGbp) : 0
  const topGoalPct =
    topGoal && topGoal.targetGbp > 0
      ? Math.min(100, Math.round((topGoalCurrentGbp / topGoal.targetGbp) * 100))
      : 0
  const topGoalIsLinked = Boolean(topGoal?.linkedSources && topGoal.linkedSources.length > 0)

  return (
    <div className="space-y-5">
      {/* Hero Net Worth Card */}
      <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-5">
        <div className="flex items-start justify-between gap-2">
          <div>
            <p className="text-xs font-medium uppercase tracking-wider text-[#687588]">
              {scope === 'household' ? 'Household Net Worth' : 'Personal Net Worth'}
            </p>
            <h1 className="mt-1 text-3xl font-semibold tracking-tight tabular-nums sm:text-4xl">
              {formatMoney(netWorthInCurrency, currency)}
            </h1>
            {chartData.hasTrend ? (
              <p
                className={`mt-1.5 inline-flex items-center gap-1 text-xs font-medium tabular-nums ${
                  delta >= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
                }`}
              >
                {delta >= 0 ? (
                  <ArrowUpRight className="h-3.5 w-3.5" />
                ) : (
                  <ArrowDownRight className="h-3.5 w-3.5" />
                )}
                {formatMoney(delta, currency, { signed: true })} ({deltaPct >= 0 ? '+' : ''}
                {deltaPct.toFixed(1)}%) · {range}
              </p>
            ) : (
              <p className="mt-1.5 text-xs text-[#687588]">
                Live valuation · Nightly snapshots building trend history
              </p>
            )}
          </div>

          {chartData.hasTrend && (
            <div className="flex gap-1 rounded-lg bg-[#090b0e] p-1">
              {(['1M', '3M', '1Y', 'ALL'] as RangeKey[]).map((key) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setRange(key)}
                  className={`rounded-md px-2 py-1 text-[11px] font-medium transition ${
                    range === key
                      ? 'bg-[#171d26] text-[#f3f5f7]'
                      : 'text-[#687588] hover:text-[#98a4b5]'
                  }`}
                >
                  {key}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="mt-4">
          {chartData.hasTrend ? (
            <SparklineChart
              labels={chartData.labels}
              series={[
                { label: 'Net Worth', values: chartData.values, color: '#22c58b', fill: true },
              ]}
              formatY={(v) => formatMoney(v, currency, { compact: true })}
              ariaLabel={`Net worth trend over ${range}`}
            />
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-dashed border-[#273140] bg-[#090b0e] px-3.5 py-3 text-xs text-[#98a4b5]">
              <span>
                {netWorthHistory.length === 1
                  ? `1 snapshot captured (${netWorthHistory[0].date}). Trend chart unlocks after the next nightly capture.`
                  : 'No historical snapshots saved yet — EventBridge captures automatically at 23:59 UTC.'}
              </span>
              <div className="flex shrink-0 items-center gap-2">
                <button
                  type="button"
                  onClick={() => void backfillNetWorthHistory(12)}
                  className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-[#22c58b] px-2.5 py-1 text-[11px] font-semibold text-[#06130e] hover:bg-[#1eb37d]"
                >
                  Build 12M History
                </button>
                <button
                  type="button"
                  onClick={() => runAutomationNow('nightly_snapshot')}
                  className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1 text-[11px] font-medium text-[#22c58b] hover:border-[#22c58b]/40"
                >
                  <Camera className="h-3 w-3" />
                  Capture Now
                </button>
              </div>
            </div>
          )}
        </div>

        <div className="mt-4 grid grid-cols-3 gap-2.5 border-t border-[#1f2733] pt-3.5 text-xs">
          <button
            type="button"
            onClick={() => setActiveTab('invest')}
            className="rounded-lg bg-[#090b0e] p-2.5 text-left transition hover:bg-[#171d26]"
          >
            <span className="flex items-center gap-1 text-[11px] text-[#687588]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#22c58b]" />
              Equities
            </span>
            <p className="mt-0.5 text-sm font-semibold tabular-nums text-[#f3f5f7]">
              {formatMoney(equitiesTotalInCurrency, currency, { compact: true })}
            </p>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('wealth')}
            className="rounded-lg bg-[#090b0e] p-2.5 text-left transition hover:bg-[#171d26]"
          >
            <span className="flex items-center gap-1 text-[11px] text-[#687588]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#e5a54b]" />
              Cash
            </span>
            <p className="mt-0.5 text-sm font-semibold tabular-nums text-[#f3f5f7]">
              {formatMoney(cashTotal, currency, { compact: true })}
            </p>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('wealth')}
            className="rounded-lg bg-[#090b0e] p-2.5 text-left transition hover:bg-[#171d26]"
          >
            <span className="flex items-center gap-1 text-[11px] text-[#687588]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#38bdf8]" />
              <span className="truncate">{thirdTileLabel}</span>
            </span>
            <p className="mt-0.5 text-sm font-semibold tabular-nums text-[#f3f5f7]">
              {formatMoney(otherAssetsTotal, currency, { compact: true })}
            </p>
          </button>
        </div>

        <div className="mt-3 flex items-center justify-between text-xs text-[#687588] tabular-nums">
          <span>
            Assets{' '}
            <strong className="text-[#f3f5f7]">
              {formatMoney(assetsInCurrency, currency, { compact: true })}
            </strong>
          </span>
          <span>
            Liabilities{' '}
            <strong className="text-[#f06464]">
              {formatMoney(liabilitiesInCurrency, currency, { compact: true })}
            </strong>
          </span>
        </div>
      </section>

      {/* Today · Second Brain Command Strip */}
      <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => setActiveTab('brain')}
            className="flex items-center gap-2 text-left text-xs font-semibold uppercase tracking-wider text-[#f3f5f7] hover:text-[#22c58b]"
          >
            <Brain className="h-3.5 w-3.5 text-[#38bdf8]" />
            Today · Second Brain
          </button>
          <div className="flex items-center gap-2">
            <span className="inline-flex items-center gap-1 rounded-full bg-[#e5a54b]/15 px-2 py-0.5 text-[11px] font-semibold tabular-nums text-[#e5a54b]">
              <Flame className="h-3 w-3" />
              {brainWorkoutStats.current_streak_days}d streak · {brainWorkoutStats.workouts_7d}/7d
            </span>
            <button
              type="button"
              onClick={() => openQuickAdd('todo')}
              className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-2 py-1 text-[11px] font-medium text-[#98a4b5] hover:border-[#2d3848] hover:text-[#f3f5f7]"
            >
              <Plus className="h-3 w-3" />
              Todo
            </button>
            <button
              type="button"
              onClick={() => openQuickAdd('workout')}
              className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-2 py-1 text-[11px] font-medium text-[#98a4b5] hover:border-[#2d3848] hover:text-[#f3f5f7]"
            >
              <Dumbbell className="h-3 w-3" />
              Workout
            </button>
          </div>
        </div>

        {/* 7-day workout dots */}
        <div className="mt-3 flex items-center justify-between rounded-lg bg-[#090b0e] px-3 py-2">
          <span className="text-[11px] text-[#687588]">Last 7 days training</span>
          <div className="flex items-center gap-1.5">
            {last7DaysActivity.map((day) => (
              <div key={day.iso} className="flex flex-col items-center gap-0.5" title={day.iso}>
                <span
                  className={`h-2.5 w-2.5 rounded-full transition ${
                    day.active ? 'bg-[#22c58b]' : 'bg-[#1f2733]'
                  }`}
                />
                <span className="text-[9px] text-[#687588]">{day.label}</span>
              </div>
            ))}
          </div>
        </div>

        {/* Top Open Todos */}
        {topOpenTodos.length > 0 ? (
          <ul className="mt-3 space-y-1.5">
            {topOpenTodos.map((todo) => {
              const isOverdue = Boolean(todo.date && todo.date < todayIso)
              const isToday = Boolean(todo.date && todo.date === todayIso)
              const rec = String(todo.metadata?.recurrence || '')
              return (
                <li
                  key={todo.id}
                  className="flex items-center justify-between gap-2 rounded-lg border border-[#1f2733]/70 bg-[#090b0e] px-3 py-2 text-xs"
                >
                  <button
                    type="button"
                    onClick={() => void patchBrainItem(todo.id, { status: 'done' })}
                    aria-label={`Complete ${todo.title}`}
                    className="flex min-w-0 flex-1 items-center gap-2.5 text-left"
                  >
                    <Circle className="h-4 w-4 shrink-0 text-[#687588] transition hover:text-[#22c58b]" />
                    <span className="truncate font-medium text-[#f3f5f7]">{todo.title}</span>
                  </button>
                  <div className="flex shrink-0 items-center gap-1.5">
                    {rec && (
                      <span className="inline-flex items-center gap-0.5 rounded-full bg-[#38bdf8]/12 px-1.5 py-0.5 text-[10px] capitalize text-[#38bdf8]">
                        <Repeat className="h-2.5 w-2.5" />
                        {rec}
                      </span>
                    )}
                    {todo.date && (
                      <span
                        className={`text-[10px] font-medium tabular-nums ${
                          isOverdue
                            ? 'text-[#f06464]'
                            : isToday
                              ? 'text-[#22c58b]'
                              : 'text-[#687588]'
                        }`}
                      >
                        {isOverdue ? 'Overdue' : isToday ? 'Today' : todo.date}
                      </span>
                    )}
                  </div>
                </li>
              )
            })}
          </ul>
        ) : (
          <p className="mt-3 text-xs text-[#687588]">
            No open todos — add one above or ask Gemini to remember an action item.
          </p>
        )}
      </section>

      {/* Actionable Triage Banner if uncategorized items exist */}
      {uncategorizedCount > 0 && (
        <button
          type="button"
          onClick={() => setActiveTab('spend')}
          className="flex w-full items-center justify-between rounded-xl border border-[#e5a54b]/35 bg-[#e5a54b]/10 px-4 py-3 text-left transition hover:bg-[#e5a54b]/15"
        >
          <div className="flex items-center gap-3">
            <Sparkles className="h-4 w-4 shrink-0 text-[#e5a54b]" />
            <div>
              <p className="text-sm font-medium text-[#f3f5f7]">
                {uncategorizedCount} imported transactions need categorization
              </p>
              <p className="text-xs text-[#98a4b5]">Tap to triage &amp; auto-save regex rules</p>
            </div>
          </div>
          <ChevronRight className="h-4 w-4 text-[#e5a54b]" />
        </button>
      )}

      {/* Monthly Spend + Primary Goal Row */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold">{latestMonthLabel} Spend</h2>
            <button
              type="button"
              onClick={() => setActiveTab('spend')}
              className="text-xs font-medium text-[#22c58b] hover:underline"
            >
              Details
            </button>
          </div>
          <p className="mt-2 text-2xl font-semibold tabular-nums">
            {formatMoney(totalSpend, currency)}
          </p>
          <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-[#171d26]">
            <div className="h-full rounded-full bg-[#22c58b]" style={{ width: `${jointPct}%` }} />
          </div>
          <div className="mt-2 flex justify-between text-xs text-[#98a4b5]">
            <span>Joint · {jointPct}%</span>
            <span>Personal · {personalPct}%</span>
          </div>
        </section>

        <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-1.5">
              <h2 className="truncate text-sm font-semibold">
                {topGoal ? topGoal.title : 'Financial Goals'}
              </h2>
              {topGoalIsLinked && (
                <span className="inline-flex shrink-0 items-center gap-0.5 rounded-full bg-[#38bdf8]/15 px-1.5 py-0.5 text-[10px] font-semibold text-[#38bdf8]">
                  <Link2 className="h-2.5 w-2.5" />
                  Live
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={() => setActiveTab('hub')}
              className="shrink-0 text-xs font-medium text-[#22c58b] hover:underline"
            >
              {topGoal ? 'All Goals' : 'Set a Goal'}
            </button>
          </div>
          {topGoal ? (
            <>
              <div className="mt-2 flex items-baseline justify-between">
                <p className="text-2xl font-semibold tabular-nums">
                  {formatMoney(convertCurrency(topGoalCurrentGbp, 'GBP', currency), currency)}
                </p>
                <span className="text-xs text-[#98a4b5] tabular-nums">
                  of {formatMoney(convertCurrency(topGoal.targetGbp, 'GBP', currency), currency)}
                </span>
              </div>
              <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-[#171d26]">
                <div
                  className="h-full rounded-full bg-[#e5a54b]"
                  style={{ width: `${topGoalPct}%` }}
                />
              </div>
              <p className="mt-2 truncate text-xs text-[#98a4b5]">
                {topGoalPct}% funded · {topGoal.linkedLabel}
              </p>
            </>
          ) : (
            <p className="mt-3 text-xs text-[#687588]">
              No goals created yet. Open the Hub tab to set a target and link accounts or
              portfolios.
            </p>
          )}
        </section>
      </div>

      {/* Daily Automations Pulse */}
      <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Bot className="h-4 w-4 text-[#22c58b]" />
            <h2 className="text-sm font-semibold">Daily Automations</h2>
          </div>
          <button
            type="button"
            onClick={() => setActiveTab('hub')}
            className="text-xs font-medium text-[#22c58b] hover:underline"
          >
            Manage
          </button>
        </div>

        <ul className="mt-3 divide-y divide-[#1f2733]">
          {automations.slice(0, 3).map((job) => (
            <li
              key={job.id}
              className="flex items-center justify-between py-2.5 first:pt-0 last:pb-0"
            >
              <div>
                <p className="text-sm font-medium text-[#f3f5f7]">{job.name}</p>
                <p className="text-xs text-[#687588]">
                  {job.schedule} · Last run {job.lastRun}
                </p>
              </div>
              <span
                className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                  job.enabled
                    ? 'bg-[#22c58b]/15 text-[#22c58b]'
                    : 'bg-[#171d26] text-[#98a4b5]'
                }`}
              >
                {job.enabled ? (
                  <CheckCircle2 className="h-3 w-3" />
                ) : (
                  <PauseCircle className="h-3 w-3" />
                )}
                {job.enabled ? 'Active' : 'Paused'}
              </span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  )
}
