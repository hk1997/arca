import { useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  Activity,
  Bot,
  CalendarClock,
  Check,
  ChevronDown,
  ChevronUp,
  Compass,
  FileBarChart2,
  KeyRound,
  Landmark,
  LineChart,
  Link2,
  Pencil,
  Play,
  Plus,
  Repeat,
  ShieldCheck,
  Sparkles,
  Target,
  Trash2,
  TrendingUp,
  UserPlus,
  Users,
  X,
} from 'lucide-react'
import { type FinancialGoal, convertCurrency, formatMoney } from '../data/mockData'
import { FeatureJobsCard } from '../components/FeatureJobsCard'
import { WhatsAppIntegrationCard } from '../components/WhatsAppIntegrationCard'
import { WisdomHatchTrackerCard } from '../components/WisdomHatchTrackerCard'
import { apiFetch } from '../lib/api'
import { useArca } from '../state/arcaStore'

interface HealthInfo {
  status: string
  env: string
  db: string
}

const GOAL_CATEGORIES = ['Housing', 'Safety Net', 'Savings', 'Retirement', 'Travel', 'Education']

const UPCOMING_MODULES = [
  {
    name: 'AI Stock Research',
    tag: 'Phase 2',
    icon: LineChart,
    desc: 'Revamped fundamentals, DCF & SEC summaries',
  },
  {
    name: 'Morning Briefing',
    tag: 'Automation',
    icon: CalendarClock,
    desc: 'Daily market + cashflow + calendar digest',
  },
  {
    name: 'Subscription Radar',
    tag: 'Automation',
    icon: Repeat,
    desc: 'Auto-detect recurring bills & renewals',
  },
  {
    name: 'Obsidian & MCP Sync',
    tag: 'Integration',
    icon: Sparkles,
    desc: 'Push wealth notes & research to your vault',
  },
]

function computeMonthlyPaceGbp(remainingGbp: number, targetDate: string): {
  monthsLeft: number
  perMonthGbp: number
} {
  if (remainingGbp <= 0) return { monthsLeft: 0, perMonthGbp: 0 }
  const targetMs = Date.parse(targetDate)
  if (!Number.isFinite(targetMs)) return { monthsLeft: 0, perMonthGbp: 0 }
  const diffMonths = Math.max(1, Math.ceil((targetMs - Date.now()) / (30.4375 * 86_400_000)))
  return { monthsLeft: diffMonths, perMonthGbp: remainingGbp / diffMonths }
}

export function HubView() {
  const {
    mode,
    userEmail,
    householdMembers,
    logout,
    goals,
    allAccounts,
    portfolios,
    holdings,
    automations,
    latestDigest,
    rules,
    currency,
    setActiveTab,
    openGoalMindMap,
    openPortfolioInInvest,
    toggleAutomation,
    runAutomationNow,
    openQuickAdd,
    createInviteCode,
    joinHousehold,
    createGoal,
    updateGoal,
    deleteGoal,
  } = useArca()

  const [health, setHealth] = useState<HealthInfo | null>(null)
  const [inviteCode, setInviteCode] = useState<string | null>(null)
  const [joinCode, setJoinCode] = useState('')
  const [joining, setJoining] = useState(false)
  const [platformOpen, setPlatformOpen] = useState(false)

  // Personal API Keys & Connected OAuth AI Clients for Gemini App / CLI MCP
  const [apiKeys, setApiKeys] = useState<
    Array<{ id: string; name: string; prefix: string; created_at: string }>
  >([])
  const [oauthClients, setOauthClients] = useState<
    Array<{
      client_id: string
      client_name: string
      scope: string
      connected_at: string
      last_refreshed_at: string
      expires_at: number
    }>
  >([])
  const [newKeyName, setNewKeyName] = useState('Gemini CLI MCP')
  const [creatingKey, setCreatingKey] = useState(false)
  const [freshApiKey, setFreshApiKey] = useState<string | null>(null)
  const [copiedMcpUrl, setCopiedMcpUrl] = useState(false)
  const remoteMcpUrl =
    typeof window !== 'undefined' && window.location.hostname !== 'localhost'
      ? `${window.location.origin}/mcp`
      : 'https://arca.hardikkhandelwal.com/mcp'

  // Create / Edit Goal Modal State (supports linking Accounts & Portfolios!)
  const [goalModalOpen, setGoalModalOpen] = useState(false)
  const [editingGoalId, setEditingGoalId] = useState<string | null>(null)
  const [savingGoal, setSavingGoal] = useState(false)
  const [confirmDeleteGoalId, setConfirmDeleteGoalId] = useState<string | null>(null)
  const [goalError, setGoalError] = useState<string | null>(null)
  const [goalTitle, setGoalTitle] = useState('')
  const [goalCategory, setGoalCategory] = useState('Savings')
  const [goalTarget, setGoalTarget] = useState('')
  const [goalCurrent, setGoalCurrent] = useState('')
  const [goalDate, setGoalDate] = useState('2028-01-01')
  const [linkedAccountIds, setLinkedAccountIds] = useState<string[]>([])
  const [linkedPortfolioIds, setLinkedPortfolioIds] = useState<string[]>([])

  const portfolioValueGbpById = useMemo(() => {
    const map = new Map<string, number>()
    for (const h of holdings) {
      const valGbp = convertCurrency(h.shares * h.price, h.currency, 'GBP')
      map.set(h.portfolioId, (map.get(h.portfolioId) ?? 0) + valGbp)
    }
    return map
  }, [holdings])

  const selectedLinkedPreviewGbp = useMemo(() => {
    let total = 0
    for (const accId of linkedAccountIds) {
      const acc = allAccounts.find((a) => a.id === accId)
      if (!acc) continue
      const gbp = convertCurrency(acc.balance, acc.currency, 'GBP')
      total += acc.classification === 'liability' ? -gbp : gbp
    }
    for (const portId of linkedPortfolioIds) {
      total += portfolioValueGbpById.get(portId) ?? 0
    }
    return Math.max(0, total)
  }, [linkedAccountIds, linkedPortfolioIds, allAccounts, portfolioValueGbpById])

  const hasSelectedLinks = linkedAccountIds.length > 0 || linkedPortfolioIds.length > 0

  const openNewGoalModal = () => {
    setEditingGoalId(null)
    setGoalTitle('')
    setGoalCategory('Savings')
    setGoalTarget('')
    setGoalCurrent('')
    setGoalDate('2028-01-01')
    setLinkedAccountIds([])
    setLinkedPortfolioIds([])
    setGoalError(null)
    setGoalModalOpen(true)
  }

  const openEditGoalModal = (g: FinancialGoal) => {
    setEditingGoalId(g.id)
    setGoalTitle(g.title)
    setGoalCategory(g.category || 'Savings')
    setGoalTarget(String(Math.round(convertCurrency(g.targetGbp, 'GBP', currency))))
    setGoalCurrent(String(Math.round(convertCurrency(g.currentGbp, 'GBP', currency))))
    setGoalDate(g.targetDate.slice(0, 10))
    setLinkedAccountIds(g.linkedAccountIds ?? [])
    setLinkedPortfolioIds(g.linkedPortfolioIds ?? [])
    setGoalError(null)
    setGoalModalOpen(true)
  }

  const toggleLinkedAccount = (id: string) => {
    setLinkedAccountIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    )
  }

  const toggleLinkedPortfolio = (id: string) => {
    setLinkedPortfolioIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    )
  }

  const handleSaveGoal = async (e: FormEvent) => {
    e.preventDefault()
    if (!goalTitle.trim() || !Number(goalTarget) || savingGoal) return
    setSavingGoal(true)
    setGoalError(null)
    try {
      const names: string[] = [
        ...linkedAccountIds
          .map((id) => allAccounts.find((a) => a.id === id)?.name)
          .filter((x): x is string => Boolean(x)),
        ...linkedPortfolioIds
          .map((id) => portfolios.find((p) => p.id === id)?.name)
          .filter((x): x is string => Boolean(x)),
      ]
      const computedLabel = names.length > 0 ? names.join(' + ') : 'Manual'

      if (editingGoalId) {
        await updateGoal(editingGoalId, {
          title: goalTitle,
          category: goalCategory,
          targetAmount: Number(goalTarget),
          currentAmount: hasSelectedLinks
            ? convertCurrency(selectedLinkedPreviewGbp, 'GBP', currency)
            : Number(goalCurrent) || 0,
          targetDate: goalDate,
          linkedLabel: computedLabel,
          linkedAccountIds,
          linkedPortfolioIds,
        })
      } else {
        await createGoal({
          title: goalTitle,
          category: goalCategory,
          targetAmount: Number(goalTarget),
          currentAmount: hasSelectedLinks
            ? convertCurrency(selectedLinkedPreviewGbp, 'GBP', currency)
            : Number(goalCurrent) || 0,
          targetDate: goalDate,
          linkedLabel: computedLabel,
          linkedAccountIds,
          linkedPortfolioIds,
        })
      }
      setGoalModalOpen(false)
    } catch (err: unknown) {
      setGoalError(err instanceof Error ? err.message : 'Failed to save goal')
    } finally {
      setSavingGoal(false)
    }
  }

  const handleJoinHousehold = async (e: FormEvent) => {
    e.preventDefault()
    if (!joinCode.trim() || joining) return
    setJoining(true)
    try {
      await joinHousehold(joinCode)
      setJoinCode('')
    } finally {
      setJoining(false)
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
    if (mode === 'live') {
      apiFetch<Array<{ id: string; name: string; prefix: string; created_at: string }>>(
        '/api/v1/api-keys',
      )
        .then((keys) => {
          if (active && Array.isArray(keys)) setApiKeys(keys)
        })
        .catch(() => {})
      apiFetch<
        Array<{
          client_id: string
          client_name: string
          scope: string
          connected_at: string
          last_refreshed_at: string
          expires_at: number
        }>
      >('/api/v1/oauth/clients')
        .then((clients) => {
          if (active && Array.isArray(clients)) setOauthClients(clients)
        })
        .catch(() => {})
    }
    return () => {
      active = false
    }
  }, [mode])

  const handleCreateApiKey = async (e: FormEvent) => {
    e.preventDefault()
    if (creatingKey || mode !== 'live') return
    setCreatingKey(true)
    try {
      const res = await apiFetch<{
        id: string
        name: string
        prefix: string
        api_key: string
        created_at: string
      }>('/api/v1/api-keys', {
        method: 'POST',
        body: JSON.stringify({ name: newKeyName.trim() || 'Gemini CLI MCP' }),
      })
      setFreshApiKey(res.api_key)
      setApiKeys((prev) => [
        { id: res.id, name: res.name, prefix: res.prefix, created_at: res.created_at },
        ...prev,
      ])
    } finally {
      setCreatingKey(false)
    }
  }

  const handleRevokeApiKey = async (keyId: string) => {
    setApiKeys((prev) => prev.filter((k) => k.id !== keyId))
    if (mode === 'live') {
      await apiFetch(`/api/v1/api-keys/${keyId}`, { method: 'DELETE' }).catch(() => {})
    }
  }

  const handleRevokeOauthClient = async (clientId: string) => {
    setOauthClients((prev) => prev.filter((c) => c.client_id !== clientId))
    if (mode === 'live') {
      await apiFetch(`/api/v1/oauth/clients/${clientId}`, { method: 'DELETE' }).catch(() => {})
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Hub &amp; Automations</h1>
        <p className="text-xs text-[#687588]">
          Live-linked goals, scheduled AWS workflows &amp; household settings
        </p>
      </div>

      {/* Financial Goals */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-sm font-semibold">
            <Target className="h-4 w-4 text-[#e5a54b]" />
            Financial Goals
          </h2>
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={openGoalMindMap}
              className="inline-flex items-center gap-1 rounded-lg border border-[#a855f7]/40 bg-[#a855f7]/12 px-2.5 py-1 text-xs font-medium text-[#c084fc] transition hover:bg-[#a855f7]/20"
            >
              <Compass className="h-3.5 w-3.5" />
              Goal Mind Map
            </button>
            <button
              type="button"
              onClick={openNewGoalModal}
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
            No financial goals yet. Create one and link your cash accounts or equity portfolios to
            track live progress automatically.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {goals.map((g) => {
              const currentGbp = g.effectiveCurrentGbp ?? g.currentGbp
              const pct =
                g.targetGbp > 0 ? Math.min(100, Math.round((currentGbp / g.targetGbp) * 100)) : 0
              const remainingGbp = Math.max(0, g.targetGbp - currentGbp)
              const pace = computeMonthlyPaceGbp(remainingGbp, g.targetDate)
              const linkedSources = g.linkedSources ?? []
              const isLinked = linkedSources.length > 0

              return (
                <div
                  key={g.id}
                  className="flex flex-col justify-between rounded-xl border border-[#1f2733] bg-[#11151b] p-4"
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <p className="truncate text-sm font-semibold text-[#f3f5f7]">{g.title}</p>
                          {isLinked && (
                            <span className="inline-flex items-center gap-0.5 rounded-full bg-[#38bdf8]/15 px-1.5 py-0.5 text-[10px] font-semibold text-[#38bdf8]">
                              <Link2 className="h-2.5 w-2.5" />
                              Live Linked
                            </span>
                          )}
                        </div>
                        <p className="mt-0.5 text-xs text-[#687588]">
                          {g.category} · Target {g.targetDate.slice(0, 7)}
                        </p>
                      </div>
                      <div className="flex shrink-0 items-center gap-1">
                        <span className="mr-1 text-xs font-semibold tabular-nums text-[#e5a54b]">
                          {pct}%
                        </span>
                        <button
                          type="button"
                          aria-label={`Edit ${g.title}`}
                          onClick={() => openEditGoalModal(g)}
                          className="rounded-md p-1 text-[#687588] hover:bg-[#171d26] hover:text-[#f3f5f7]"
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </button>
                        {confirmDeleteGoalId === g.id ? (
                          <button
                            type="button"
                            onClick={() => {
                              void deleteGoal(g.id)
                              setConfirmDeleteGoalId(null)
                            }}
                            className="rounded-md bg-[#f06464] px-2 py-0.5 text-[10px] font-semibold text-white"
                          >
                            Confirm
                          </button>
                        ) : (
                          <button
                            type="button"
                            aria-label={`Delete ${g.title}`}
                            onClick={() => setConfirmDeleteGoalId(g.id)}
                            className="rounded-md p-1 text-[#687588] hover:bg-[#f06464]/15 hover:text-[#f06464]"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </div>
                    </div>

                    <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-[#171d26]">
                      <div
                        className={`h-full rounded-full ${
                          pct >= 100 ? 'bg-[#22c58b]' : 'bg-[#e5a54b]'
                        }`}
                        style={{ width: `${pct}%` }}
                      />
                    </div>

                    <div className="mt-2 flex items-baseline justify-between text-xs tabular-nums text-[#98a4b5]">
                      <span className="font-semibold text-[#f3f5f7]">
                        {formatMoney(convertCurrency(currentGbp, 'GBP', currency), currency)}
                      </span>
                      <span>
                        of {formatMoney(convertCurrency(g.targetGbp, 'GBP', currency), currency)}
                      </span>
                    </div>

                    <p className="mt-1.5 text-[11px] tabular-nums text-[#687588]">
                      {remainingGbp <= 0
                        ? 'Goal funded!'
                        : pace.monthsLeft > 0
                          ? `Need ${formatMoney(convertCurrency(pace.perMonthGbp, 'GBP', currency), currency)}/mo (${pace.monthsLeft} mo left)`
                          : `${formatMoney(convertCurrency(remainingGbp, 'GBP', currency), currency)} remaining`}
                    </p>
                  </div>

                  {/* Linked Accounts & Portfolios Chips */}
                  {isLinked && (
                    <div className="mt-3 flex flex-wrap gap-1.5 border-t border-[#1f2733] pt-2.5">
                      {linkedSources.map((src) => (
                        <button
                          key={`${src.kind}-${src.id}`}
                          type="button"
                          onClick={() =>
                            src.kind === 'portfolio'
                              ? openPortfolioInInvest(src.id)
                              : setActiveTab('wealth')
                          }
                          className="inline-flex items-center gap-1 rounded-full border border-[#1f2733] bg-[#090b0e] px-2 py-0.5 text-[10px] text-[#98a4b5] transition hover:border-[#2d3848] hover:text-[#f3f5f7]"
                        >
                          {src.kind === 'portfolio' ? (
                            <TrendingUp className="h-2.5 w-2.5 text-[#22c58b]" />
                          ) : (
                            <Landmark className="h-2.5 w-2.5 text-[#e5a54b]" />
                          )}
                          <span className="max-w-[120px] truncate">{src.name}</span>
                          <span className="font-semibold tabular-nums text-[#f3f5f7]">
                            {formatMoney(convertCurrency(src.valueGbp, 'GBP', currency), currency, {
                              compact: true,
                            })}
                          </span>
                        </button>
                      ))}
                    </div>
                  )}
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
            <li
              key={job.id}
              className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between"
            >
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

      {/* Autonomous Feature Pipeline (Owner-Only, Mac Worker & GitHub Status) */}
      <FeatureJobsCard mode={mode} />

      {/* WhatsApp Selective Capture */}
      <WhatsAppIntegrationCard mode={mode} householdMembers={householdMembers} />

      {/* Wisdom Hatch Portfolio Tracker */}
      <WisdomHatchTrackerCard mode={mode} />

      {/* Latest Monthly Wealth & Spend Digest */}
      <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <FileBarChart2 className="h-4 w-4 text-[#38bdf8]" />
            <h2 className="text-sm font-semibold">Latest Monthly Digest</h2>
          </div>
          <button
            type="button"
            onClick={() => runAutomationNow('monthly_digest')}
            className="text-xs font-medium text-[#22c58b] hover:underline"
          >
            {latestDigest?.hasDigest ? 'Refresh Digest' : 'Generate Now'}
          </button>
        </div>

        {latestDigest?.hasDigest ? (
          <div className="mt-3 space-y-3">
            <div className="grid grid-cols-3 gap-2.5 text-xs tabular-nums">
              <div className="rounded-lg bg-[#090b0e] p-3">
                <p className="text-[11px] text-[#687588]">{latestDigest.month} Spend</p>
                <p className="mt-0.5 text-sm font-semibold text-[#f3f5f7]">
                  {formatMoney(convertCurrency(latestDigest.spendGbp ?? 0, 'GBP', currency), currency)}
                </p>
                {latestDigest.spendMomPct !== null && latestDigest.spendMomPct !== undefined && (
                  <p
                    className={`mt-0.5 text-[10px] font-medium ${
                      latestDigest.spendMomPct <= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
                    }`}
                  >
                    {latestDigest.spendMomPct >= 0 ? '+' : ''}
                    {latestDigest.spendMomPct.toFixed(1)}% MoM
                  </p>
                )}
              </div>
              <div className="rounded-lg bg-[#090b0e] p-3">
                <p className="text-[11px] text-[#687588]">Net Worth</p>
                <p className="mt-0.5 text-sm font-semibold text-[#22c58b]">
                  {formatMoney(
                    convertCurrency(latestDigest.netWorthGbp ?? 0, 'GBP', currency),
                    currency,
                    { compact: true },
                  )}
                </p>
                <p className="mt-0.5 text-[10px] text-[#687588]">
                  {latestDigest.goalsCount ?? 0} active goals
                </p>
              </div>
              <div className="rounded-lg bg-[#090b0e] p-3">
                <p className="text-[11px] text-[#687588]">Joint Spend</p>
                <p className="mt-0.5 text-sm font-semibold text-[#f3f5f7]">
                  {formatMoney(
                    convertCurrency(latestDigest.jointSpendGbp ?? 0, 'GBP', currency),
                    currency,
                    { compact: true },
                  )}
                </p>
                <p className="mt-0.5 text-[10px] text-[#687588]">Household share</p>
              </div>
            </div>

            {latestDigest.topCategories && latestDigest.topCategories.length > 0 && (
              <div className="flex flex-wrap gap-1.5 text-[11px] tabular-nums">
                {latestDigest.topCategories.map((c) => (
                  <span
                    key={c.category}
                    className="rounded-full border border-[#1f2733] bg-[#090b0e] px-2.5 py-1 text-[#98a4b5]"
                  >
                    {c.category}:{' '}
                    <strong className="text-[#f3f5f7]">
                      {formatMoney(convertCurrency(c.amountGbp, 'GBP', currency), currency)}
                    </strong>
                  </span>
                ))}
              </div>
            )}
          </div>
        ) : (
          <p className="mt-2.5 text-xs text-[#687588]">
            No digest generated yet. Tap &ldquo;Generate Now&rdquo; to compile your latest monthly
            spend delta, top categories, and live net worth recap.
          </p>
        )}
      </section>

      {/* Linked Household & Partner Invite / Join */}
      <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <Users className="h-4 w-4 text-[#22c58b]" />
            Linked Household
          </div>
          <span className="text-xs text-[#687588]">
            {rules.length} regex rules · {mode} mode
          </span>
        </div>

        <p className="mt-2 text-xs text-[#98a4b5]">
          Signed in as <span className="text-[#f3f5f7]">{userEmail}</span>
          {householdMembers.length > 0 &&
            ` · Linked with ${householdMembers.map((m) => m.name || m.email).join(' & ')}`}
        </p>

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void createInviteCode().then(setInviteCode)}
            className="rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-1.5 text-xs font-medium text-[#f3f5f7] hover:border-[#2d3848]"
          >
            Generate Partner Invite
          </button>
          <button
            type="button"
            onClick={logout}
            className="rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-1.5 text-xs font-medium text-[#98a4b5] hover:text-[#f3f5f7]"
          >
            Sign Out
          </button>
        </div>

        {inviteCode && (
          <p className="mt-2.5 rounded-lg border border-[#22c58b]/30 bg-[#22c58b]/10 px-3 py-2 font-mono text-xs text-[#22c58b]">
            Share Invite Code (valid 7 days): <strong>{inviteCode}</strong>
          </p>
        )}

        <form onSubmit={(e) => void handleJoinHousehold(e)} className="mt-3 flex gap-2">
          <input
            placeholder="Have a partner invite code? Enter here..."
            value={joinCode}
            onChange={(e) => setJoinCode(e.target.value)}
            className="flex-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-1.5 font-mono text-xs uppercase text-[#f3f5f7] outline-none focus:border-[#22c58b]"
          />
          <button
            type="submit"
            disabled={joining || !joinCode.trim()}
            className="inline-flex items-center gap-1 rounded-lg bg-[#171d26] px-3 py-1.5 text-xs font-medium text-[#f3f5f7] ring-1 ring-[#2d3848] hover:bg-[#1f2733] disabled:opacity-40"
          >
            <UserPlus className="h-3.5 w-3.5 text-[#22c58b]" />
            {joining ? 'Joining...' : 'Join'}
          </button>
        </form>
      </section>

      {/* Gemini App / CLI MCP & Personal API Keys */}
      <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <KeyRound className="h-4 w-4 text-[#38bdf8]" />
            Gemini App / CLI MCP &amp; API Keys
          </div>
          <span className="text-xs text-[#687588]">{apiKeys.length} active</span>
        </div>

        <div className="mt-2.5 rounded-lg border border-[#38bdf8]/25 bg-[#38bdf8]/5 p-3 text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium text-[#bae6fd]">
              Remote MCP Connector (Gemini App, Claude, ChatGPT)
            </span>
            <button
              type="button"
              onClick={() => {
                void navigator.clipboard?.writeText(remoteMcpUrl)
                setCopiedMcpUrl(true)
                window.setTimeout(() => setCopiedMcpUrl(false), 1800)
              }}
              className="rounded-md border border-[#38bdf8]/35 bg-[#090b0e] px-2 py-0.5 text-[11px] font-medium text-[#38bdf8] hover:bg-[#171d26]"
            >
              {copiedMcpUrl ? 'Copied!' : 'Copy URL'}
            </button>
          </div>
          <code className="mt-1.5 block break-all rounded bg-[#090b0e] px-2.5 py-1.5 font-mono text-[11px] text-[#f3f5f7]">
            {remoteMcpUrl}
          </code>
          <p className="mt-1.5 text-[11px] text-[#98a4b5]">
            In <strong className="text-[#f3f5f7]">gemini.google.com</strong> &rarr; Settings &rarr;
            Connected Apps &rarr; <strong className="text-[#f3f5f7]">Add a custom app</strong>,
            paste this URL and sign in with your Arca email code, password, or API key.
          </p>
        </div>

        {/* Connected AI Clients (OAuth 2.1 Sessions) */}
        <div className="mt-3 rounded-lg border border-[#1f2733] bg-[#090b0e] p-3">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#f3f5f7]">
              Connected AI Clients (OAuth 2.1)
            </span>
            <span className="text-[11px] text-[#687588]">{oauthClients.length} connected</span>
          </div>
          {oauthClients.length === 0 ? (
            <p className="mt-1.5 text-[11px] text-[#687588]">
              {mode === 'live'
                ? 'No active OAuth sessions tracked yet. New or refreshed Gemini App connections appear here.'
                : 'Sign in on AWS to manage live OAuth AI client sessions.'}
            </p>
          ) : (
            <ul className="mt-2 divide-y divide-[#1f2733]">
              {oauthClients.map((c) => (
                <li
                  key={c.client_id}
                  className="flex items-center justify-between gap-2 py-2 text-xs first:pt-0 last:pb-0"
                >
                  <div className="min-w-0">
                    <p className="truncate font-medium text-[#f3f5f7]">{c.client_name}</p>
                    <p className="truncate text-[10px] text-[#687588]">
                      {c.scope} · Last active{' '}
                      {c.last_refreshed_at ? c.last_refreshed_at.slice(0, 10) : 'recently'}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleRevokeOauthClient(c.client_id)}
                    className="shrink-0 rounded-md border border-[#f06464]/35 bg-[#f06464]/10 px-2 py-0.5 text-[11px] font-medium text-[#f06464] hover:bg-[#f06464]/20"
                  >
                    Disconnect
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <p className="mt-3 text-xs text-[#687588]">
          Or generate a revocable Personal API Key for local Gemini CLI (
          <code className="font-mono text-[#98a4b5]">arca-mcp</code>):
        </p>

        <form onSubmit={(e) => void handleCreateApiKey(e)} className="mt-3 flex gap-2">
          <input
            placeholder="Key label e.g. Gemini CLI Mac"
            value={newKeyName}
            onChange={(e) => setNewKeyName(e.target.value)}
            className="flex-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
          />
          <button
            type="submit"
            disabled={creatingKey || mode !== 'live'}
            className="rounded-lg bg-[#22c58b] px-3 py-1.5 text-xs font-semibold text-[#06130e] disabled:opacity-40"
          >
            {creatingKey ? 'Creating...' : 'Generate Key'}
          </button>
        </form>

        {freshApiKey && (
          <div className="mt-2.5 rounded-lg border border-[#22c58b]/35 bg-[#22c58b]/10 p-3 text-xs">
            <p className="font-medium text-[#22c58b]">
              Copy your new API key now (shown once only):
            </p>
            <code className="mt-1 block break-all rounded bg-[#090b0e] px-2.5 py-1.5 font-mono text-[11px] text-[#f3f5f7]">
              {freshApiKey}
            </code>
          </div>
        )}

        {apiKeys.length > 0 && (
          <ul className="mt-3 divide-y divide-[#1f2733] rounded-lg border border-[#1f2733] bg-[#090b0e]">
            {apiKeys.map((k) => (
              <li key={k.id} className="flex items-center justify-between px-3 py-2 text-xs">
                <div>
                  <span className="font-medium text-[#f3f5f7]">{k.name}</span>
                  <span className="ml-2 font-mono text-[11px] text-[#687588]">{k.prefix}</span>
                </div>
                <button
                  type="button"
                  onClick={() => void handleRevokeApiKey(k.id)}
                  className="text-[11px] font-medium text-[#f06464] hover:underline"
                >
                  Revoke
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Collapsible Platform Roadmap & AWS Diagnostics */}
      <section className="rounded-xl border border-[#1f2733] bg-[#11151b]">
        <button
          type="button"
          onClick={() => setPlatformOpen((v) => !v)}
          className="flex w-full items-center justify-between px-4 py-3 text-left text-xs font-semibold text-[#98a4b5] hover:text-[#f3f5f7]"
        >
          <span className="inline-flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-[#22c58b]" />
            Platform Roadmap &amp; AWS Diagnostics
          </span>
          {platformOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
        </button>

        {platformOpen && (
          <div className="space-y-4 border-t border-[#1f2733] p-4">
            <div className="rounded-lg border border-[#1f2733] bg-[#090b0e] p-3 text-xs">
              <div className="flex items-center justify-between">
                <span className="text-[#98a4b5]">API Lambda (/api/health)</span>
                <span className="inline-flex items-center gap-1 font-mono text-[#22c58b]">
                  <Activity className="h-3.5 w-3.5" />
                  {health ? `${health.status} (${health.env})` : 'mock mode'}
                </span>
              </div>
              <div className="mt-1.5 flex items-center justify-between">
                <span className="text-[#98a4b5]">DynamoDB Table</span>
                <span className="font-mono text-[#f3f5f7]">{health?.db ?? 'eu-north-1 ready'}</span>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              {UPCOMING_MODULES.map(({ name, tag, icon: Icon, desc }) => (
                <div
                  key={name}
                  className="rounded-xl border border-dashed border-[#2d3848] bg-[#090b0e]/70 p-3.5"
                >
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <Icon className="h-4 w-4 text-[#98a4b5]" />
                      <span className="text-xs font-medium text-[#f3f5f7]">{name}</span>
                    </div>
                    <span className="rounded-full bg-[#171d26] px-2 py-0.5 text-[10px] font-medium text-[#98a4b5]">
                      {tag}
                    </span>
                  </div>
                  <p className="mt-1 text-[11px] text-[#687588]">{desc}</p>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* Create / Edit Goal Modal (with Multi-Select Linked Accounts & Portfolios) */}
      {goalModalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={editingGoalId ? 'Edit financial goal' : 'Create financial goal'}
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 sm:items-center sm:p-4"
        >
          <div className="max-h-[90dvh] w-full max-w-md overflow-y-auto rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">
                {editingGoalId ? 'Edit Financial Goal' : 'New Financial Goal'}
              </h2>
              <button
                type="button"
                onClick={() => setGoalModalOpen(false)}
                aria-label="Close goal modal"
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={(e) => void handleSaveGoal(e)} className="mt-4 space-y-3.5">
              <div className="grid grid-cols-3 gap-2.5">
                <div className="col-span-2">
                  <label htmlFor="goal-title" className="block text-xs font-medium text-[#98a4b5]">
                    Goal Title
                  </label>
                  <input
                    id="goal-title"
                    required
                    placeholder="e.g. House Deposit, FI Target"
                    value={goalTitle}
                    onChange={(e) => setGoalTitle(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                  />
                </div>
                <div>
                  <label htmlFor="goal-cat" className="block text-xs font-medium text-[#98a4b5]">
                    Category
                  </label>
                  <select
                    id="goal-cat"
                    value={goalCategory}
                    onChange={(e) => setGoalCategory(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-2.5 py-2 text-sm text-[#f3f5f7]"
                  >
                    {GOAL_CATEGORIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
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
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm tabular-nums text-[#f3f5f7]"
                  />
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
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7]"
                  />
                </div>
              </div>

              {/* Link Equity Portfolios & Accounts Picker */}
              <div className="space-y-2.5 rounded-xl border border-[#1f2733] bg-[#090b0e] p-3">
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#f3f5f7]">
                    <Link2 className="h-3.5 w-3.5 text-[#38bdf8]" />
                    Auto-Link Portfolios &amp; Accounts
                  </span>
                  {hasSelectedLinks && (
                    <span className="text-xs font-semibold tabular-nums text-[#22c58b]">
                      Live:{' '}
                      {formatMoney(
                        convertCurrency(selectedLinkedPreviewGbp, 'GBP', currency),
                        currency,
                      )}
                    </span>
                  )}
                </div>
                <p className="text-[11px] text-[#687588]">
                  Tap any portfolios or bank/savings accounts below to track their live combined
                  value automatically.
                </p>

                {portfolios.length > 0 && (
                  <div>
                    <p className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-[#687588]">
                      Equity Portfolios
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {portfolios.map((p) => {
                        const active = linkedPortfolioIds.includes(p.id)
                        const valGbp = portfolioValueGbpById.get(p.id) ?? 0
                        return (
                          <button
                            key={p.id}
                            type="button"
                            onClick={() => toggleLinkedPortfolio(p.id)}
                            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                              active
                                ? 'bg-[#22c58b]/20 text-[#22c58b] ring-1 ring-[#22c58b]/50'
                                : 'bg-[#11151b] text-[#98a4b5] ring-1 ring-[#1f2733] hover:text-[#f3f5f7]'
                            }`}
                          >
                            {active && <Check className="h-3 w-3" />}
                            <span>{p.name}</span>
                            <span className="tabular-nums opacity-75">
                              {formatMoney(convertCurrency(valGbp, 'GBP', currency), currency, {
                                compact: true,
                              })}
                            </span>
                          </button>
                        )
                      })}
                    </div>
                  </div>
                )}

                {allAccounts.length > 0 && (
                  <div>
                    <p className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-[#687588]">
                      Cash, Property &amp; Pension Accounts
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {allAccounts
                        .filter((a) => a.classification === 'asset')
                        .map((a) => {
                          const active = linkedAccountIds.includes(a.id)
                          return (
                            <button
                              key={a.id}
                              type="button"
                              onClick={() => toggleLinkedAccount(a.id)}
                              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                                active
                                  ? 'bg-[#38bdf8]/20 text-[#38bdf8] ring-1 ring-[#38bdf8]/50'
                                  : 'bg-[#11151b] text-[#98a4b5] ring-1 ring-[#1f2733] hover:text-[#f3f5f7]'
                              }`}
                            >
                              {active && <Check className="h-3 w-3" />}
                              <span>{a.name}</span>
                              <span className="tabular-nums opacity-75">
                                {formatMoney(
                                  convertCurrency(a.balance, a.currency, currency),
                                  currency,
                                  { compact: true },
                                )}
                              </span>
                            </button>
                          )
                        })}
                    </div>
                  </div>
                )}
              </div>

              {!hasSelectedLinks && (
                <div>
                  <label htmlFor="goal-curr" className="block text-xs font-medium text-[#98a4b5]">
                    Saved So Far (Manual, {currency})
                  </label>
                  <input
                    id="goal-curr"
                    type="number"
                    min="0"
                    value={goalCurrent}
                    onChange={(e) => setGoalCurrent(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm tabular-nums text-[#f3f5f7]"
                  />
                </div>
              )}

              {goalError && (
                <p
                  role="alert"
                  className="rounded-lg bg-[#f06464]/15 px-3 py-2 text-xs text-[#f06464]"
                >
                  {goalError}
                </p>
              )}
              <button
                type="submit"
                disabled={savingGoal}
                className="w-full rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] disabled:opacity-60"
              >
                {savingGoal
                  ? 'Saving...'
                  : editingGoalId
                    ? 'Save Goal Changes'
                    : 'Create Goal'}
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
