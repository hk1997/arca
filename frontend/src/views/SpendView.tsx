import { useMemo, useState, type FormEvent } from 'react'
import {
  Check,
  ChevronLeft,
  ChevronRight,
  Loader2,
  Pencil,
  Plus,
  Repeat,
  Scale,
  Search,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  TrendingUp,
  Upload,
  X,
} from 'lucide-react'
import { OwnerChip } from '../components/OwnerChip'
import { SparklineChart } from '../components/SparklineChart'
import { type ExpenseItem, convertCurrency, formatMoney } from '../data/mockData'
import { type ExpensePreviewRow, useArca } from '../state/arcaStore'

function formatMonthLabel(ym: string): string {
  const [y, m] = ym.split('-').map(Number)
  if (!y || !m) return ym
  return new Date(y, m - 1, 1).toLocaleDateString('en-GB', { month: 'long', year: 'numeric' })
}

function formatShortMonth(ym: string): string {
  const [y, m] = ym.split('-').map(Number)
  if (!y || !m) return ym
  return new Date(y, m - 1, 1).toLocaleDateString('en-GB', { month: 'short', year: '2-digit' })
}

function normalizeMerchantKey(raw: string): string {
  return raw
    .toUpperCase()
    .replace(/\*[A-Z0-9]+/g, '')
    .replace(/\b\d{3,}\b/g, '')
    .replace(/[^A-Z0-9\s]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .split(' ')
    .slice(0, 3)
    .join(' ')
}

export function SpendView() {
  const {
    expenses,
    availableCategories,
    rules,
    budget,
    currency,
    scope,
    categorizeExpense,
    updateExpense,
    deleteExpense,
    previewExpensesCsv,
    commitExpensesCsv,
    createCategoryRule,
    deleteCategoryRule,
    saveBudget,
  } = useArca()

  const [subTab, setSubTab] = useState<'overview' | 'trends' | 'recurring'>('overview')

  const months = useMemo(() => {
    const set = new Set<string>(expenses.map((e) => e.month).filter(Boolean))
    if (set.size === 0) set.add(new Date().toISOString().slice(0, 7))
    return [...set].sort()
  }, [expenses])

  const [selectedMonth, setSelectedMonth] = useState<string | null>(null)
  const month =
    selectedMonth && months.includes(selectedMonth) ? selectedMonth : months[months.length - 1]
  const monthIdx = Math.max(0, months.indexOf(month))
  const prevMonth = monthIdx > 0 ? months[monthIdx - 1] : null

  const [filter, setFilter] = useState<'all' | 'joint' | 'personal'>('all')
  const [selectedCategoryFilter, setSelectedCategoryFilter] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [csvStatus, setCsvStatus] = useState<string | null>(null)

  // Smart Bank CSV Preview Modal State
  const [csvModalOpen, setCsvModalOpen] = useState(false)
  const [csvIsJoint, setCsvIsJoint] = useState(false)
  const [analyzingCsv, setAnalyzingCsv] = useState(false)
  const [committingCsv, setCommittingCsv] = useState(false)
  const [detectedBank, setDetectedBank] = useState<string | null>(null)
  const [previewRows, setPreviewRows] = useState<ExpensePreviewRow[]>([])
  const [previewMeta, setPreviewMeta] = useState<{ dups: number; transfers: number }>({
    dups: 0,
    transfers: 0,
  })

  // Budget Modal (Overall + Per-Category Limits)
  const [budgetOpen, setBudgetOpen] = useState(false)
  const [budgetInput, setBudgetInput] = useState('')
  const [catBudgetsInput, setCatBudgetsInput] = useState<Record<string, string>>({})
  const [savingBudget, setSavingBudget] = useState(false)

  // Expense Edit Modal
  const [editingExpense, setEditingExpense] = useState<ExpenseItem | null>(null)
  const [editMerchant, setEditMerchant] = useState('')
  const [editAmount, setEditAmount] = useState('')
  const [editCategory, setEditCategory] = useState('Groceries')
  const [editCustomCategory, setEditCustomCategory] = useState('')
  const [editJoint, setEditJoint] = useState(false)
  const [editIsRefund, setEditIsRefund] = useState(false)
  const [confirmDelExp, setConfirmDelExp] = useState(false)
  const [savingExp, setSavingExp] = useState(false)

  // Custom Triage Category per item
  const [triageCustomById, setTriageCustomById] = useState<Record<string, string>>({})

  // Regex Rules Drawer / Panel
  const [rulesOpen, setRulesOpen] = useState(false)
  const [newRulePattern, setNewRulePattern] = useState('')
  const [newRuleCategory, setNewRuleCategory] = useState('Groceries')
  const [savingRule, setSavingRule] = useState(false)

  const handleAnalyzeCsv = async (file: File | undefined) => {
    if (!file || analyzingCsv) return
    setAnalyzingCsv(true)
    setCsvStatus(null)
    try {
      const res = await previewExpensesCsv(file, csvIsJoint)
      setDetectedBank(res.detected_bank)
      setPreviewRows(res.rows)
      setPreviewMeta({ dups: res.duplicates_count, transfers: res.transfers_count })
    } catch (err: unknown) {
      setCsvStatus(err instanceof Error ? err.message : 'Could not parse CSV')
      setCsvModalOpen(false)
    } finally {
      setAnalyzingCsv(false)
    }
  }

  const handleCommitPreview = async () => {
    const selected = previewRows.filter((r) => r.selected)
    if (selected.length === 0 || committingCsv) return
    setCommittingCsv(true)
    try {
      const msg = await commitExpensesCsv(
        selected.map((r) => ({
          date: r.date,
          merchant: r.merchant,
          amount: r.amount,
          currency: r.currency,
          category: r.category,
          is_joint: r.is_joint,
        })),
      )
      setCsvStatus(msg)
      setPreviewRows([])
      setDetectedBank(null)
      setCsvModalOpen(false)
    } finally {
      setCommittingCsv(false)
    }
  }

  const uncategorized = useMemo(() => expenses.filter((e) => e.uncategorized), [expenses])

  const monthFiltered = useMemo(() => {
    return expenses.filter((e) => {
      if (e.month !== month || e.uncategorized) return false
      if (filter === 'joint' && !e.isJoint) return false
      if (filter === 'personal' && e.isJoint) return false
      return true
    })
  }, [expenses, month, filter])

  const filtered = useMemo(() => {
    return monthFiltered.filter((e) => {
      if (selectedCategoryFilter && e.category !== selectedCategoryFilter) return false
      if (query.trim()) {
        const q = query.toLowerCase()
        return e.merchant.toLowerCase().includes(q) || e.category.toLowerCase().includes(q)
      }
      return true
    })
  }, [monthFiltered, selectedCategoryFilter, query])

  const totalGbp = monthFiltered.reduce((sum, e) => sum + e.amountGbp, 0)

  const prevMonthTotalGbp = useMemo(() => {
    if (!prevMonth) return 0
    return expenses
      .filter((e) => {
        if (e.month !== prevMonth || e.uncategorized) return false
        if (filter === 'joint' && !e.isJoint) return false
        if (filter === 'personal' && e.isJoint) return false
        return true
      })
      .reduce((sum, e) => sum + e.amountGbp, 0)
  }, [expenses, prevMonth, filter])

  const momDeltaPct =
    prevMonth && prevMonthTotalGbp > 0
      ? ((totalGbp - prevMonthTotalGbp) / prevMonthTotalGbp) * 100
      : null

  const budgetLimitGbp = budget.monthlyLimitGbp
  const budgetPct = budgetLimitGbp > 0 ? (totalGbp / budgetLimitGbp) * 100 : 0

  const byCategory = useMemo(() => {
    const map = new Map<string, number>()
    for (const item of monthFiltered) {
      map.set(item.category, (map.get(item.category) ?? 0) + item.amountGbp)
    }
    return [...map.entries()].sort((a, b) => b[1] - a[1])
  }, [monthFiltered])

  // Joint vs Individual payments breakdown for selected month
  const paymentBreakdown = useMemo(() => {
    const monthRows = expenses.filter((e) => e.month === month && !e.uncategorized)
    if (monthRows.length === 0) return null
    let jointGbp = 0
    let jointCount = 0
    let individualGbp = 0
    let individualCount = 0
    for (const e of monthRows) {
      if (e.isJoint) {
        jointGbp += e.amountGbp
        jointCount += 1
      } else {
        individualGbp += e.amountGbp
        individualCount += 1
      }
    }
    const total = jointGbp + individualGbp
    const rawJointPct = total > 0 ? Math.round((jointGbp / total) * 100) : 0
    const jointPct = Math.max(0, Math.min(100, rawJointPct))
    const individualPct = total > 0 ? Math.max(0, Math.min(100, 100 - jointPct)) : 0
    return {
      jointGbp,
      jointCount,
      jointPct,
      individualGbp,
      individualCount,
      individualPct,
    }
  }, [expenses, month])

  // Multi-month Trends Analytics
  const trendsData = useMemo(() => {
    const byMonth = new Map<string, { totalGbp: number; jointGbp: number }>()
    const catTotals = new Map<string, number>()
    for (const e of expenses) {
      if (e.uncategorized || !e.month) continue
      const cur = byMonth.get(e.month) ?? { totalGbp: 0, jointGbp: 0 }
      cur.totalGbp += e.amountGbp
      if (e.isJoint) cur.jointGbp += e.amountGbp
      byMonth.set(e.month, cur)
      catTotals.set(e.category, (catTotals.get(e.category) ?? 0) + e.amountGbp)
    }
    const sortedMonths = [...byMonth.keys()].sort()
    const totals = sortedMonths.map((m) => byMonth.get(m)!.totalGbp)
    const joints = sortedMonths.map((m) => byMonth.get(m)!.jointGbp)
    const grandTotalGbp = totals.reduce((s, v) => s + v, 0)
    const avgGbp = totals.length > 0 ? grandTotalGbp / totals.length : 0
    const maxIdx = totals.length > 0 ? totals.indexOf(Math.max(...totals)) : -1
    const minIdx = totals.length > 0 ? totals.indexOf(Math.min(...totals)) : -1
    const topCats = [...catTotals.entries()]
      .sort((a, b) => b[1] - a[1])
      .slice(0, 8)
      .map(([cat, gbp]) => ({
        category: cat,
        totalGbp: gbp,
        avgMonthlyGbp: sortedMonths.length > 0 ? gbp / sortedMonths.length : gbp,
      }))
    return {
      labels: sortedMonths.map(formatShortMonth),
      totalsGbp: totals,
      jointsGbp: joints,
      monthCount: sortedMonths.length,
      grandTotalGbp,
      avgGbp,
      highest: maxIdx >= 0 ? { month: formatShortMonth(sortedMonths[maxIdx]), gbp: totals[maxIdx] } : null,
      lowest: minIdx >= 0 ? { month: formatShortMonth(sortedMonths[minIdx]), gbp: totals[minIdx] } : null,
      topCats,
    }
  }, [expenses])

  const [loggingBills, setLoggingBills] = useState(false)

  // Recurring Bills & Subscriptions Radar (merchants appearing across >= 2 distinct months)
  const currentMonthIso = new Date().toISOString().slice(0, 7)
  const recurringBills = useMemo(() => {
    const groups = new Map<
      string,
      {
        display: string
        category: string
        months: Set<string>
        amountsGbp: number[]
        lastDate: string
        isJoint: boolean
      }
    >()
    for (const e of expenses) {
      if (e.uncategorized || !e.merchant || e.amountGbp <= 0 || e.isRefund) continue
      const key = normalizeMerchantKey(e.merchant)
      if (!key || key.length < 3) continue
      const g = groups.get(key) ?? {
        display: e.merchant,
        category: e.category,
        months: new Set<string>(),
        amountsGbp: [],
        lastDate: e.date,
        isJoint: e.isJoint,
      }
      g.months.add(e.month)
      g.amountsGbp.push(e.amountGbp)
      if (e.date >= g.lastDate) {
        g.lastDate = e.date
        g.display = e.merchant
        g.category = e.category
        g.isJoint = e.isJoint
      }
      groups.set(key, g)
    }

    const detected = [...groups.values()]
      .filter((g) => g.months.size >= 2)
      .map((g) => {
        const avgGbp = g.amountsGbp.reduce((s, v) => s + v, 0) / g.amountsGbp.length
        const minA = Math.min(...g.amountsGbp)
        const maxA = Math.max(...g.amountsGbp)
        const isFixed = avgGbp > 0 && (maxA - minA) / avgGbp <= 0.15
        return {
          merchant: g.display,
          category: g.category,
          monthsSeen: g.months.size,
          occurrences: g.amountsGbp.length,
          avgGbp,
          lastDate: g.lastDate,
          isFixed,
          isJoint: g.isJoint,
          loggedThisMonth: g.months.has(currentMonthIso),
        }
      })
      .sort((a, b) => Number(b.isFixed) - Number(a.isFixed) || b.avgGbp - a.avgGbp)

    const fixedMonthlyGbp = detected
      .filter((d) => d.isFixed)
      .reduce((sum, d) => sum + d.avgGbp, 0)
    const missingFixed = detected.filter((d) => d.isFixed && !d.loggedThisMonth)
    const allRecurringMonthlyGbp = detected.reduce((sum, d) => sum + d.avgGbp, 0)
    return { items: detected, fixedMonthlyGbp, allRecurringMonthlyGbp, missingFixed }
  }, [expenses, currentMonthIso])

  const handleLogRecurringBills = async (
    bills: Array<{ merchant: string; category: string; avgGbp: number; isJoint: boolean }>,
  ) => {
    if (loggingBills || bills.length === 0) return
    setLoggingBills(true)
    try {
      const todayIso = new Date().toISOString().slice(0, 10)
      await commitExpensesCsv(
        bills.map((b) => ({
          date: todayIso,
          merchant: b.merchant,
          amount: Number(b.avgGbp.toFixed(2)),
          currency: 'GBP',
          category: b.category,
          is_joint: b.isJoint,
        })),
      )
    } finally {
      setLoggingBills(false)
    }
  }

  const openEditExpense = (item: ExpenseItem) => {
    const isRef = Boolean(item.isRefund) || item.amountGbp < 0
    setEditingExpense(item)
    setEditMerchant(item.merchant)
    setEditAmount(
      String(Number(Math.abs(convertCurrency(item.amountGbp, 'GBP', currency)).toFixed(2))),
    )
    setEditCategory(item.category)
    setEditCustomCategory('')
    setEditJoint(item.isJoint)
    setEditIsRefund(isRef)
    setConfirmDelExp(false)
  }

  const handleSaveExpenseEdit = async (e: FormEvent) => {
    e.preventDefault()
    if (!editingExpense || savingExp) return
    const num = Number(editAmount)
    if (!Number.isFinite(num) || num <= 0) return
    setSavingExp(true)
    try {
      await updateExpense(editingExpense.id, {
        merchant: editMerchant.trim() || editingExpense.merchant,
        amount: num,
        category: editCustomCategory.trim() || editCategory,
        isJoint: editJoint,
        isRefund: editIsRefund,
      })
      setEditingExpense(null)
    } finally {
      setSavingExp(false)
    }
  }

  const openBudgetModal = () => {
    setBudgetInput(
      budgetLimitGbp > 0 ? String(Math.round(convertCurrency(budgetLimitGbp, 'GBP', currency))) : '',
    )
    const mapped: Record<string, string> = {}
    for (const cat of availableCategories.slice(0, 8)) {
      const limGbp = budget.categoryLimitsGbp[cat]
      mapped[cat] = limGbp && limGbp > 0 ? String(Math.round(convertCurrency(limGbp, 'GBP', currency))) : ''
    }
    setCatBudgetsInput(mapped)
    setBudgetOpen(true)
  }

  const handleSaveBudget = async (e: FormEvent) => {
    e.preventDefault()
    if (savingBudget) return
    const num = Number(budgetInput) || 0
    if (!Number.isFinite(num) || num < 0) return
    setSavingBudget(true)
    try {
      const catLimits: Record<string, number> = {}
      for (const [k, raw] of Object.entries(catBudgetsInput)) {
        const v = Number(raw)
        if (Number.isFinite(v) && v > 0) catLimits[k] = v
      }
      await saveBudget(num, catLimits)
      setBudgetOpen(false)
    } finally {
      setSavingBudget(false)
    }
  }

  const handleCreateRule = async (e: FormEvent) => {
    e.preventDefault()
    if (!newRulePattern.trim() || savingRule) return
    setSavingRule(true)
    try {
      await createCategoryRule(newRulePattern, newRuleCategory)
      setNewRulePattern('')
    } finally {
      setSavingRule(false)
    }
  }

  const selectedPreviewCount = previewRows.filter((r) => r.selected).length

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Spending</h1>
          <p className="text-xs text-[#687588]">
            Smart bank imports, couple split, budgets &amp; trends
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setRulesOpen((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
              rulesOpen
                ? 'border-[#22c58b]/40 bg-[#22c58b]/12 text-[#22c58b]'
                : 'border-[#1f2733] bg-[#11151b] text-[#f3f5f7] hover:border-[#2d3848]'
            }`}
          >
            <SlidersHorizontal className="h-3.5 w-3.5" />
            Rules ({rules.length})
          </button>
          <button
            type="button"
            onClick={() => {
              setPreviewRows([])
              setDetectedBank(null)
              setCsvModalOpen(true)
            }}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#22c58b] px-3 py-1.5 text-xs font-semibold text-[#06130e] transition hover:bg-[#1eb37d]"
          >
            <Upload className="h-3.5 w-3.5" />
            Import CSV
          </button>
        </div>
      </div>

      {/* Sub-Tabs */}
      <div className="grid grid-cols-3 gap-1 rounded-xl bg-[#11151b] p-1 ring-1 ring-[#1f2733]">
        {(
          [
            { id: 'overview', label: 'Overview' },
            { id: 'trends', label: `Trends (${trendsData.monthCount}M)` },
            { id: 'recurring', label: `Recurring (${recurringBills.items.length})` },
          ] as const
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setSubTab(t.id)}
            className={`rounded-lg py-2 text-xs font-semibold transition ${
              subTab === t.id ? 'bg-[#171d26] text-[#f3f5f7]' : 'text-[#687588] hover:text-[#98a4b5]'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {csvStatus && (
        <div
          role="status"
          className="rounded-xl border border-[#22c58b]/30 bg-[#22c58b]/10 px-4 py-3 text-xs text-[#f3f5f7]"
        >
          {csvStatus}
        </div>
      )}

      {/* Regex Rules Manager (Collapsible) */}
      {rulesOpen && (
        <section className="space-y-3 rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold">Auto-Categorization Regex Rules</h2>
              <p className="text-[11px] text-[#687588]">
                Applied automatically on CSV preview &amp; retro-applied to uncategorized items
              </p>
            </div>
            <button
              type="button"
              onClick={() => setRulesOpen(false)}
              className="rounded-lg p-1 text-[#98a4b5] hover:bg-[#171d26]"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <form onSubmit={(e) => void handleCreateRule(e)} className="flex flex-wrap gap-2">
            <input
              placeholder="Pattern e.g. TESCO|SAINSBURY|WAITROSE"
              value={newRulePattern}
              onChange={(e) => setNewRulePattern(e.target.value)}
              className="min-w-[160px] flex-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-1.5 font-mono text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
            />
            <select
              value={newRuleCategory}
              onChange={(e) => setNewRuleCategory(e.target.value)}
              className="rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
            >
              {availableCategories.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
            <button
              type="submit"
              disabled={savingRule || !newRulePattern.trim()}
              className="inline-flex items-center gap-1 rounded-lg bg-[#22c58b] px-3 py-1.5 text-xs font-semibold text-[#06130e] disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" />
              Add Rule
            </button>
          </form>

          {rules.length === 0 ? (
            <p className="text-xs text-[#687588]">No rules saved yet.</p>
          ) : (
            <ul className="max-h-56 divide-y divide-[#1f2733] overflow-y-auto rounded-lg border border-[#1f2733] bg-[#090b0e]">
              {rules.map((r) => (
                <li key={r.id} className="flex items-center justify-between px-3 py-2 text-xs">
                  <div className="min-w-0 truncate">
                    <span className="font-mono text-[#f3f5f7]">/{r.pattern}/</span>
                    <span className="mx-1.5 text-[#687588]">→</span>
                    <span className="rounded-full bg-[#171d26] px-2 py-0.5 text-[11px] font-medium text-[#22c58b]">
                      {r.category}
                    </span>
                  </div>
                  <button
                    type="button"
                    aria-label={`Delete rule ${r.pattern}`}
                    onClick={() => void deleteCategoryRule(r.id)}
                    className="rounded p-1 text-[#687588] hover:text-[#f06464]"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {subTab === 'overview' && (
        <>
          {/* Month Stepper + Total + MoM + Monthly Budget */}
          <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
            <div className="flex items-center justify-between">
              <button
                type="button"
                disabled={monthIdx === 0}
                onClick={() => {
                  setSelectedMonth(months[Math.max(0, monthIdx - 1)])
                  setSelectedCategoryFilter(null)
                }}
                aria-label="Previous month"
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26] disabled:opacity-30"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <div className="text-center">
                <p className="text-xs font-medium text-[#687588]">{formatMonthLabel(month)}</p>
                <div className="mt-0.5 flex flex-wrap items-center justify-center gap-2">
                  <p className="text-2xl font-semibold tabular-nums">
                    {formatMoney(convertCurrency(totalGbp, 'GBP', currency), currency)}
                  </p>
                  {momDeltaPct !== null && (
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold tabular-nums ${
                        momDeltaPct <= 0
                          ? 'bg-[#22c58b]/15 text-[#22c58b]'
                          : 'bg-[#f06464]/15 text-[#f06464]'
                      }`}
                    >
                      {momDeltaPct >= 0 ? '+' : ''}
                      {momDeltaPct.toFixed(0)}% vs prev
                    </span>
                  )}
                </div>
              </div>
              <button
                type="button"
                disabled={monthIdx === months.length - 1}
                onClick={() => {
                  setSelectedMonth(months[Math.min(months.length - 1, monthIdx + 1)])
                  setSelectedCategoryFilter(null)
                }}
                aria-label="Next month"
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26] disabled:opacity-30"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>

            {/* Budget Progress Bar */}
            <div className="mt-3.5 rounded-lg border border-[#1f2733] bg-[#090b0e] p-3">
              <div className="flex items-center justify-between text-xs">
                <span className="text-[#98a4b5]">
                  {budgetLimitGbp > 0 ? (
                    <>
                      Monthly Budget:{' '}
                      <strong className="tabular-nums text-[#f3f5f7]">
                        {formatMoney(convertCurrency(budgetLimitGbp, 'GBP', currency), currency)}
                      </strong>
                    </>
                  ) : (
                    'No monthly or category budgets set'
                  )}
                </span>
                <button
                  type="button"
                  onClick={openBudgetModal}
                  className="text-[11px] font-medium text-[#22c58b] hover:underline"
                >
                  {budgetLimitGbp > 0 ? 'Edit Budgets' : 'Set Budgets'}
                </button>
              </div>
              {budgetLimitGbp > 0 && (
                <>
                  <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-[#171d26]">
                    <div
                      className={`h-full rounded-full transition-all ${
                        budgetPct > 100
                          ? 'bg-[#f06464]'
                          : budgetPct >= 80
                            ? 'bg-[#e5a54b]'
                            : 'bg-[#22c58b]'
                      }`}
                      style={{ width: `${Math.max(0, Math.min(100, budgetPct))}%` }}
                    />
                  </div>
                  <div className="mt-1.5 flex justify-between text-[11px] tabular-nums text-[#687588]">
                    <span>{budgetPct.toFixed(0)}% used</span>
                    <span className={budgetPct > 100 ? 'text-[#f06464]' : 'text-[#22c58b]'}>
                      {budgetPct > 100
                        ? `Over by ${formatMoney(convertCurrency(totalGbp - budgetLimitGbp, 'GBP', currency), currency)}`
                        : `${formatMoney(convertCurrency(budgetLimitGbp - totalGbp, 'GBP', currency), currency)} left`}
                    </span>
                  </div>
                </>
              )}
            </div>

            <div className="mt-3.5 flex gap-1.5">
              {(['all', 'joint', 'personal'] as const).map((key) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setFilter(key)}
                  className={`flex-1 rounded-lg py-1.5 text-xs font-medium capitalize transition ${
                    filter === key
                      ? 'bg-[#171d26] text-[#f3f5f7] ring-1 ring-[#2d3848]'
                      : 'bg-[#090b0e] text-[#687588]'
                  }`}
                >
                  {key}
                </button>
              ))}
            </div>
          </section>

          {/* Joint vs Individual Payments Card */}
          {paymentBreakdown && (
            <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs font-semibold text-[#f3f5f7]">
                  <Scale className="h-3.5 w-3.5 text-[#38bdf8]" />
                  Joint vs Individual Payments
                </div>
                <span className="text-[11px] tabular-nums text-[#98a4b5]">
                  {paymentBreakdown.jointPct}% joint · {paymentBreakdown.individualPct}% individual
                </span>
              </div>
              <div className="mt-2.5 flex h-1.5 overflow-hidden rounded-full bg-[#171d26]">
                <div
                  className="bg-[#38bdf8] transition-all"
                  style={{ width: `${paymentBreakdown.jointPct}%` }}
                />
                <div
                  className="bg-[#22c58b] transition-all"
                  style={{ width: `${paymentBreakdown.individualPct}%` }}
                />
              </div>
              <div className="mt-2.5 grid grid-cols-2 gap-2.5 text-xs tabular-nums">
                <div className="rounded-lg bg-[#090b0e] px-3 py-2">
                  <div className="flex items-center justify-between text-[11px] text-[#687588]">
                    <span className="text-[#38bdf8]">Joint Payments</span>
                    <span>{paymentBreakdown.jointCount} items</span>
                  </div>
                  <p className="mt-0.5 font-semibold text-[#f3f5f7]">
                    {formatMoney(
                      convertCurrency(paymentBreakdown.jointGbp, 'GBP', currency),
                      currency,
                    )}
                  </p>
                </div>
                <div className="rounded-lg bg-[#090b0e] px-3 py-2">
                  <div className="flex items-center justify-between text-[11px] text-[#687588]">
                    <span className="text-[#22c58b]">Individual Payments</span>
                    <span>{paymentBreakdown.individualCount} items</span>
                  </div>
                  <p className="mt-0.5 font-semibold text-[#f3f5f7]">
                    {formatMoney(
                      convertCurrency(paymentBreakdown.individualGbp, 'GBP', currency),
                      currency,
                    )}
                  </p>
                </div>
              </div>
            </section>
          )}

          {/* Uncategorized Triage Queue (All Months + Dynamic Categories + Custom Input) */}
          {uncategorized.length > 0 && (
            <section className="rounded-xl border border-[#e5a54b]/35 bg-[#11151b] p-4">
              <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#e5a54b]">
                <Sparkles className="h-3.5 w-3.5" />
                Uncategorized Triage ({uncategorized.length})
              </div>
              <div className="mt-3 space-y-3">
                {uncategorized.map((item) => {
                  const customVal = triageCustomById[item.id] ?? ''
                  return (
                    <div
                      key={item.id}
                      className="rounded-lg border border-[#1f2733] bg-[#090b0e] p-3"
                    >
                      <div className="flex items-center justify-between">
                        <div>
                          <div className="flex items-center gap-1.5">
                            <p className="text-sm font-medium text-[#f3f5f7]">{item.merchant}</p>
                            {(item.isRefund || item.amountGbp < 0) && (
                              <span className="rounded-full bg-[#22c58b]/15 px-2 py-0.5 text-[10px] font-semibold text-[#22c58b]">
                                Refund
                              </span>
                            )}
                          </div>
                          <p className="text-xs text-[#687588]">
                            {item.date}
                            {item.month !== month && ` · ${formatMonthLabel(item.month)}`}
                          </p>
                        </div>
                        <span
                          className={`text-sm font-semibold tabular-nums ${
                            item.isRefund || item.amountGbp < 0 ? 'text-[#22c58b]' : ''
                          }`}
                        >
                          {formatMoney(convertCurrency(item.amountGbp, 'GBP', currency), currency)}
                        </span>
                      </div>
                      <div className="mt-2.5 flex flex-wrap gap-1.5">
                        {availableCategories.slice(0, 10).map((cat) => (
                          <button
                            key={cat}
                            type="button"
                            onClick={() => categorizeExpense(item.id, cat, true)}
                            className="rounded-full bg-[#171d26] px-2.5 py-1 text-[11px] font-medium text-[#f3f5f7] transition hover:bg-[#22c58b] hover:text-[#06130e]"
                          >
                            {cat}
                          </button>
                        ))}
                      </div>
                      <div className="mt-2 flex gap-1.5">
                        <input
                          placeholder="Custom category..."
                          value={customVal}
                          onChange={(e) =>
                            setTriageCustomById((prev) => ({ ...prev, [item.id]: e.target.value }))
                          }
                          className="flex-1 rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                        />
                        <button
                          type="button"
                          disabled={!customVal.trim()}
                          onClick={() => {
                            categorizeExpense(item.id, customVal.trim(), true)
                            setTriageCustomById((prev) => ({ ...prev, [item.id]: '' }))
                          }}
                          className="rounded-lg bg-[#22c58b] px-2.5 py-1 text-[11px] font-semibold text-[#06130e] disabled:opacity-40"
                        >
                          Save
                        </button>
                      </div>
                    </div>
                  )
                })}
              </div>
            </section>
          )}

          {/* Click-to-Filter Category Breakdown + Per-Category Budgets */}
          {byCategory.length > 0 && (
            <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold">By Category</h2>
                {selectedCategoryFilter ? (
                  <button
                    type="button"
                    onClick={() => setSelectedCategoryFilter(null)}
                    className="inline-flex items-center gap-1 rounded-full bg-[#22c58b]/15 px-2 py-0.5 text-[11px] font-medium text-[#22c58b]"
                  >
                    Filtering: {selectedCategoryFilter}
                    <X className="h-3 w-3" />
                  </button>
                ) : (
                  <span className="text-[11px] text-[#687588]">Tap a category to filter</span>
                )}
              </div>
              <div className="mt-3 space-y-2.5">
                {byCategory.map(([cat, gbp]) => {
                  const pct = totalGbp > 0 ? Math.round((gbp / totalGbp) * 100) : 0
                  const catLimitGbp = budget.categoryLimitsGbp[cat] || 0
                  const catBudgetPct = catLimitGbp > 0 ? (gbp / catLimitGbp) * 100 : 0
                  const barWidth =
                    gbp <= 0
                      ? 0
                      : Math.min(
                          100,
                          Math.max(4, catLimitGbp > 0 ? Math.max(0, catBudgetPct) : Math.max(0, pct)),
                        )
                  const isActive = selectedCategoryFilter === cat
                  return (
                    <button
                      key={cat}
                      type="button"
                      onClick={() =>
                        setSelectedCategoryFilter((curr) => (curr === cat ? null : cat))
                      }
                      className={`block w-full rounded-lg p-1.5 text-left transition ${
                        isActive ? 'bg-[#171d26] ring-1 ring-[#22c58b]/40' : 'hover:bg-[#171d26]/50'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <div className="flex items-center gap-1.5">
                          <span className="font-medium text-[#f3f5f7]">{cat}</span>
                          {catLimitGbp > 0 && (
                            <span
                              className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold tabular-nums ${
                                catBudgetPct > 100
                                  ? 'bg-[#f06464]/15 text-[#f06464]'
                                  : catBudgetPct >= 80
                                    ? 'bg-[#e5a54b]/15 text-[#e5a54b]'
                                    : 'bg-[#22c58b]/15 text-[#22c58b]'
                              }`}
                            >
                              {Math.max(0, catBudgetPct).toFixed(0)}% of{' '}
                              {formatMoney(convertCurrency(catLimitGbp, 'GBP', currency), currency, {
                                compact: true,
                              })}
                            </span>
                          )}
                        </div>
                        <span
                          className={`tabular-nums ${gbp < 0 ? 'font-medium text-[#22c58b]' : 'text-[#98a4b5]'}`}
                        >
                          {formatMoney(convertCurrency(gbp, 'GBP', currency), currency)} ·{' '}
                          {gbp < 0 ? 'Net credit' : `${Math.max(0, pct)}%`}
                        </span>
                      </div>
                      <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#171d26]">
                        <div
                          className={`h-full rounded-full ${
                            catLimitGbp > 0 && catBudgetPct > 100
                              ? 'bg-[#f06464]'
                              : catLimitGbp > 0 && catBudgetPct >= 80
                                ? 'bg-[#e5a54b]'
                                : 'bg-[#22c58b]'
                          }`}
                          style={{ width: `${barWidth}%` }}
                        />
                      </div>
                    </button>
                  )
                })}
              </div>
            </section>
          )}

          {/* Search + Editable Expense Feed */}
          <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
            <div className="flex items-center gap-2 rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-2">
              <Search className="h-4 w-4 text-[#687588]" />
              <input
                type="search"
                aria-label="Search expenses"
                placeholder="Search merchants or categories..."
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                className="w-full bg-transparent text-sm text-[#f3f5f7] outline-none placeholder:text-[#687588]"
              />
            </div>

            {filtered.length === 0 ? (
              <p className="py-8 text-center text-xs text-[#687588]">
                No matching expenses for this view.
              </p>
            ) : (
              <ul className="mt-3 divide-y divide-[#1f2733]">
                {filtered.map((item) => (
                  <li key={item.id}>
                    <button
                      type="button"
                      onClick={() => openEditExpense(item)}
                      className="flex w-full items-center justify-between py-3 text-left transition hover:bg-[#171d26]/40"
                    >
                      <div className="min-w-0 pr-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <p className="truncate text-sm font-medium text-[#f3f5f7]">
                            {item.merchant}
                          </p>
                          {(item.isRefund || item.amountGbp < 0) && (
                            <span className="rounded-full bg-[#22c58b]/15 px-2 py-0.5 text-[10px] font-semibold text-[#22c58b]">
                              Refund
                            </span>
                          )}
                          {scope === 'household' && (
                            <OwnerChip name={item.ownerName} isMe={item.owner === 'me'} />
                          )}
                          {item.isJoint && (
                            <span className="rounded-full bg-[#171d26] px-2 py-0.5 text-[10px] font-medium text-[#98a4b5]">
                              Joint
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-[#687588]">
                          {item.category} · {item.date}
                        </p>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <span
                          className={`text-sm font-semibold tabular-nums ${
                            item.isRefund || item.amountGbp < 0 ? 'text-[#22c58b]' : ''
                          }`}
                        >
                          {formatMoney(convertCurrency(item.amountGbp, 'GBP', currency), currency)}
                        </span>
                        <Pencil className="h-3.5 w-3.5 text-[#455061]" />
                      </div>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}

      {/* Multi-Month Spend Trends Tab */}
      {subTab === 'trends' && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5 tabular-nums">
              <p className="text-[11px] text-[#687588]">Avg Monthly Burn</p>
              <p className="mt-1 text-lg font-semibold text-[#f3f5f7]">
                {formatMoney(convertCurrency(trendsData.avgGbp, 'GBP', currency), currency)}
              </p>
              <p className="mt-0.5 text-[10px] text-[#687588]">
                Across {trendsData.monthCount} months
              </p>
            </div>
            <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5 tabular-nums">
              <p className="text-[11px] text-[#687588]">Total Tracked</p>
              <p className="mt-1 text-lg font-semibold text-[#22c58b]">
                {formatMoney(convertCurrency(trendsData.grandTotalGbp, 'GBP', currency), currency, {
                  compact: true,
                })}
              </p>
              <p className="mt-0.5 text-[10px] text-[#687588]">Categorized spend</p>
            </div>
            <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5 tabular-nums">
              <p className="text-[11px] text-[#687588]">Peak Month</p>
              <p className="mt-1 text-lg font-semibold text-[#f06464]">
                {trendsData.highest
                  ? formatMoney(convertCurrency(trendsData.highest.gbp, 'GBP', currency), currency, {
                      compact: true,
                    })
                  : '—'}
              </p>
              <p className="mt-0.5 text-[10px] text-[#687588]">
                {trendsData.highest?.month ?? ''}
              </p>
            </div>
            <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5 tabular-nums">
              <p className="text-[11px] text-[#687588]">Lowest Month</p>
              <p className="mt-1 text-lg font-semibold text-[#38bdf8]">
                {trendsData.lowest
                  ? formatMoney(convertCurrency(trendsData.lowest.gbp, 'GBP', currency), currency, {
                      compact: true,
                    })
                  : '—'}
              </p>
              <p className="mt-0.5 text-[10px] text-[#687588]">{trendsData.lowest?.month ?? ''}</p>
            </div>
          </div>

          <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-5">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <TrendingUp className="h-4 w-4 text-[#22c58b]" />
                <h2 className="text-sm font-semibold">Monthly Spend Trajectory</h2>
              </div>
              <div className="flex gap-3 text-[11px]">
                <span className="text-[#22c58b]">● Total</span>
                <span className="text-[#38bdf8]">● Joint</span>
              </div>
            </div>
            <div className="mt-4">
              {trendsData.labels.length >= 2 ? (
                <SparklineChart
                  labels={trendsData.labels}
                  series={[
                    {
                      label: 'Total Spend',
                      values: trendsData.totalsGbp.map((v) =>
                        convertCurrency(v, 'GBP', currency),
                      ),
                      color: '#22c58b',
                      fill: true,
                    },
                    {
                      label: 'Joint Spend',
                      values: trendsData.jointsGbp.map((v) =>
                        convertCurrency(v, 'GBP', currency),
                      ),
                      color: '#38bdf8',
                    },
                  ]}
                  formatY={(v) => formatMoney(v, currency, { compact: true })}
                  height={180}
                  ariaLabel="Monthly spend trend"
                />
              ) : (
                <p className="py-6 text-center text-xs text-[#687588]">
                  Add expenses across at least 2 months to visualize spend trends.
                </p>
              )}
            </div>
          </section>

          {trendsData.topCats.length > 0 && (
            <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
              <h2 className="text-sm font-semibold">All-Time Category Burn Rate</h2>
              <ul className="mt-3 divide-y divide-[#1f2733]">
                {trendsData.topCats.map((c) => (
                  <li
                    key={c.category}
                    className="flex items-center justify-between py-2.5 text-xs tabular-nums"
                  >
                    <span className="font-medium text-[#f3f5f7]">{c.category}</span>
                    <div className="text-right">
                      <span className="font-semibold text-[#f3f5f7]">
                        {formatMoney(convertCurrency(c.totalGbp, 'GBP', currency), currency)}
                      </span>
                      <span className="ml-2 text-[#687588]">
                        ({formatMoney(convertCurrency(c.avgMonthlyGbp, 'GBP', currency), currency)}
                        /mo)
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      )}

      {/* Recurring Bills & Subscriptions Radar Tab */}
      {subTab === 'recurring' && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 tabular-nums">
            <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
              <p className="text-xs text-[#687588]">Fixed Monthly Bills</p>
              <p className="mt-1 text-xl font-semibold text-[#e5a54b]">
                {formatMoney(
                  convertCurrency(recurringBills.fixedMonthlyGbp, 'GBP', currency),
                  currency,
                )}
                <span className="text-xs font-normal text-[#687588]">/mo</span>
              </p>
              <p className="mt-0.5 text-[11px] text-[#687588]">
                {formatMoney(
                  convertCurrency(recurringBills.fixedMonthlyGbp * 12, 'GBP', currency),
                  currency,
                  { compact: true },
                )}
                /yr annualized
              </p>
            </div>
            <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
              <p className="text-xs text-[#687588]">All Repeat Merchants</p>
              <p className="mt-1 text-xl font-semibold text-[#f3f5f7]">
                {recurringBills.items.length} detected
              </p>
              <p className="mt-0.5 text-[11px] text-[#687588]">Appearing across ≥2 months</p>
            </div>
          </div>

          <section className="rounded-xl border border-[#1f2733] bg-[#11151b]">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1f2733] px-4 py-3">
              <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#98a4b5]">
                <Repeat className="h-3.5 w-3.5 text-[#22c58b]" />
                Detected Subscriptions &amp; Recurring Spend
              </div>
              {recurringBills.missingFixed.length > 0 && (
                <button
                  type="button"
                  disabled={loggingBills}
                  onClick={() => void handleLogRecurringBills(recurringBills.missingFixed)}
                  className="rounded-lg bg-[#22c58b] px-2.5 py-1 text-[11px] font-semibold text-[#06130e] transition hover:bg-[#1eb37d] disabled:opacity-40"
                >
                  {loggingBills
                    ? 'Logging...'
                    : `Log ${recurringBills.missingFixed.length} Fixed Bill${recurringBills.missingFixed.length === 1 ? '' : 's'} for ${formatShortMonth(currentMonthIso)}`}
                </button>
              )}
            </div>
            {recurringBills.items.length === 0 ? (
              <p className="p-8 text-center text-xs text-[#687588]">
                No recurring merchants detected yet (needs ≥2 months of overlapping bills).
              </p>
            ) : (
              <ul className="divide-y divide-[#1f2733]">
                {recurringBills.items.map((bill) => (
                  <li
                    key={`${bill.merchant}-${bill.category}`}
                    className="flex items-center justify-between gap-3 px-4 py-3 text-sm"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <p className="truncate font-medium text-[#f3f5f7]">{bill.merchant}</p>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                            bill.isFixed
                              ? 'bg-[#e5a54b]/15 text-[#e5a54b]'
                              : 'bg-[#171d26] text-[#98a4b5]'
                          }`}
                        >
                          {bill.isFixed ? 'Fixed Bill' : 'Habitual'}
                        </span>
                      </div>
                      <p className="mt-0.5 text-xs text-[#687588]">
                        {bill.category} · {bill.monthsSeen} months ({bill.occurrences}×) · Last{' '}
                        {bill.lastDate}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-2.5 tabular-nums">
                      <div className="text-right">
                        <p className="font-semibold text-[#f3f5f7]">
                          ~{formatMoney(convertCurrency(bill.avgGbp, 'GBP', currency), currency)}
                        </p>
                        <p className="text-[10px] text-[#687588]">avg / charge</p>
                      </div>
                      {bill.loggedThisMonth ? (
                        <span className="rounded-full bg-[#22c58b]/15 px-2 py-0.5 text-[10px] font-semibold text-[#22c58b]">
                          Logged
                        </span>
                      ) : (
                        <button
                          type="button"
                          disabled={loggingBills}
                          onClick={() => void handleLogRecurringBills([bill])}
                          className="rounded-lg border border-[#2d3848] bg-[#090b0e] px-2 py-1 text-[11px] font-medium text-[#f3f5f7] transition hover:border-[#22c58b] hover:text-[#22c58b] disabled:opacity-40"
                        >
                          Log
                        </button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}

      {/* Smart Multi-Bank CSV Import + Preview Modal (Amex UK, HSBC, Monzo, Revolut) */}
      {csvModalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Import bank CSV"
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 sm:items-center sm:p-4"
        >
          <div className="max-h-[90dvh] w-full max-w-lg overflow-y-auto rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-base font-semibold">Smart Bank / Card CSV Import</h2>
                <p className="text-[11px] text-[#687588]">
                  Auto-detects Amex UK, HSBC UK, Monzo, Revolut &amp; generic CSVs
                </p>
              </div>
              <button
                type="button"
                onClick={() => setCsvModalOpen(false)}
                aria-label="Close CSV import"
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {previewRows.length === 0 ? (
              <div className="mt-4 space-y-3.5">
                <p className="text-xs text-[#98a4b5]">
                  Upload any statement to preview &amp; review before saving — duplicates, refunds,
                  and internal card/bank transfers are automatically flagged.
                </p>
                <label className="flex items-center justify-between rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-xs">
                  <span className="text-[#98a4b5]">Default imported rows as Joint Household</span>
                  <input
                    type="checkbox"
                    checked={csvIsJoint}
                    onChange={(e) => setCsvIsJoint(e.target.checked)}
                    className="h-4 w-4 accent-[#22c58b]"
                  />
                </label>
                <label className="flex w-full cursor-pointer items-center justify-center gap-2 rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] transition hover:bg-[#1eb37d]">
                  {analyzingCsv ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Upload className="h-4 w-4" />
                  )}
                  {analyzingCsv ? 'Analyzing statement...' : 'Choose CSV File to Preview'}
                  <input
                    type="file"
                    accept=".csv,text/csv"
                    disabled={analyzingCsv}
                    className="sr-only"
                    onChange={(e) => {
                      void handleAnalyzeCsv(e.target.files?.[0])
                      e.target.value = ''
                    }}
                  />
                </label>
              </div>
            ) : (
              <div className="mt-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-xs">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="rounded-full bg-[#22c58b]/15 px-2 py-0.5 text-[10px] font-semibold text-[#22c58b]">
                      {detectedBank}
                    </span>
                    <span className="text-[#98a4b5]">
                      {selectedPreviewCount} of {previewRows.length} selected
                    </span>
                  </div>
                  <div className="flex gap-2 text-[10px] text-[#687588]">
                    {previewMeta.dups > 0 && <span>{previewMeta.dups} dup</span>}
                    {previewMeta.transfers > 0 && <span>{previewMeta.transfers} transfers</span>}
                  </div>
                </div>

                <ul className="max-h-72 divide-y divide-[#1f2733] overflow-y-auto rounded-xl border border-[#1f2733] bg-[#090b0e]">
                  {previewRows.map((row) => (
                    <li
                      key={row.row_id}
                      className={`flex items-center justify-between gap-2 px-3 py-2.5 text-xs ${
                        !row.selected ? 'opacity-50' : ''
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() =>
                          setPreviewRows((prev) =>
                            prev.map((r) =>
                              r.row_id === row.row_id ? { ...r, selected: !r.selected } : r,
                            ),
                          )
                        }
                        className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border ${
                          row.selected
                            ? 'border-[#22c58b] bg-[#22c58b] text-[#06130e]'
                            : 'border-[#2d3848] bg-transparent'
                        }`}
                      >
                        {row.selected && <Check className="h-3 w-3" />}
                      </button>

                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1">
                          <span className="truncate font-medium text-[#f3f5f7]">
                            {row.merchant}
                          </span>
                          {row.is_duplicate && (
                            <span className="rounded bg-[#f06464]/15 px-1.5 py-0.5 text-[9px] font-semibold text-[#f06464]">
                              Duplicate
                            </span>
                          )}
                          {row.is_likely_transfer && (
                            <span className="rounded bg-[#e5a54b]/15 px-1.5 py-0.5 text-[9px] font-semibold text-[#e5a54b]">
                              Transfer
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 flex items-center gap-2 text-[10px] text-[#687588]">
                          <span>{row.date}</span>
                          <select
                            value={row.category}
                            onChange={(e) =>
                              setPreviewRows((prev) =>
                                prev.map((r) =>
                                  r.row_id === row.row_id ? { ...r, category: e.target.value } : r,
                                ),
                              )
                            }
                            className="rounded border border-[#1f2733] bg-[#11151b] px-1.5 py-0.5 text-[10px] text-[#98a4b5]"
                          >
                            {Array.from(
                              new Set(['Uncategorized', ...availableCategories, row.category]),
                            ).map((c) => (
                              <option key={c} value={c}>
                                {c}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            onClick={() =>
                              setPreviewRows((prev) =>
                                prev.map((r) =>
                                  r.row_id === row.row_id ? { ...r, is_joint: !r.is_joint } : r,
                                ),
                              )
                            }
                            className={`rounded px-1.5 py-0.5 text-[10px] ${
                              row.is_joint
                                ? 'bg-[#38bdf8]/15 text-[#38bdf8]'
                                : 'bg-[#171d26] text-[#687588]'
                            }`}
                          >
                            {row.is_joint ? 'Joint' : 'Solo'}
                          </button>
                        </div>
                      </div>

                      <span className="shrink-0 font-semibold tabular-nums text-[#f3f5f7]">
                        {formatMoney(convertCurrency(row.amount_gbp, 'GBP', currency), currency)}
                      </span>
                    </li>
                  ))}
                </ul>

                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setPreviewRows([])
                      setDetectedBank(null)
                    }}
                    className="rounded-xl border border-[#1f2733] px-3 py-2.5 text-xs font-medium text-[#98a4b5] hover:text-[#f3f5f7]"
                  >
                    Back
                  </button>
                  <button
                    type="button"
                    disabled={committingCsv || selectedPreviewCount === 0}
                    onClick={() => void handleCommitPreview()}
                    className="flex-1 rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] disabled:opacity-50"
                  >
                    {committingCsv
                      ? 'Importing...'
                      : `Import ${selectedPreviewCount} Selected`}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Set Monthly & Per-Category Budgets Modal */}
      {budgetOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Set monthly budget"
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 sm:items-center sm:p-4"
        >
          <div className="max-h-[88dvh] w-full max-w-sm overflow-y-auto rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">Monthly &amp; Category Budgets</h2>
              <button
                type="button"
                onClick={() => setBudgetOpen(false)}
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={(e) => void handleSaveBudget(e)} className="mt-4 space-y-3.5">
              <div>
                <label htmlFor="bud-lim" className="block text-xs font-medium text-[#98a4b5]">
                  Overall Monthly Target ({currency})
                </label>
                <input
                  id="bud-lim"
                  type="number"
                  min="0"
                  step="10"
                  placeholder="e.g. 3000"
                  value={budgetInput}
                  onChange={(e) => setBudgetInput(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2 text-sm tabular-nums text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>

              <div className="space-y-2 border-t border-[#1f2733] pt-3">
                <p className="text-xs font-medium text-[#98a4b5]">
                  Per-Category Monthly Caps (optional, {currency})
                </p>
                <div className="grid grid-cols-2 gap-2">
                  {Object.keys(catBudgetsInput).map((cat) => (
                    <div key={cat}>
                      <label className="block truncate text-[11px] text-[#687588]">{cat}</label>
                      <input
                        type="number"
                        min="0"
                        step="10"
                        placeholder="No cap"
                        value={catBudgetsInput[cat] ?? ''}
                        onChange={(e) =>
                          setCatBudgetsInput((prev) => ({ ...prev, [cat]: e.target.value }))
                        }
                        className="mt-0.5 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs tabular-nums text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                      />
                    </div>
                  ))}
                </div>
              </div>

              <button
                type="submit"
                disabled={savingBudget}
                className="w-full rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] disabled:opacity-60"
              >
                {savingBudget ? 'Saving...' : 'Save Budgets'}
              </button>
            </form>
          </div>
        </div>
      )}

      {/* Edit / Delete Expense Modal */}
      {editingExpense && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Edit expense"
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 sm:items-center sm:p-4"
        >
          <div className="w-full max-w-sm rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">Edit Expense</h2>
              <button
                type="button"
                onClick={() => setEditingExpense(null)}
                aria-label="Close edit expense"
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={(e) => void handleSaveExpenseEdit(e)} className="mt-4 space-y-3.5">
              <div
                role="group"
                aria-label="Edit entry type"
                className="grid grid-cols-2 gap-1.5 rounded-xl bg-[#090b0e] p-1"
              >
                <button
                  type="button"
                  aria-pressed={!editIsRefund}
                  onClick={() => setEditIsRefund(false)}
                  className={`rounded-lg py-1.5 text-xs font-medium transition ${
                    !editIsRefund
                      ? 'bg-[#171d26] text-[#f3f5f7]'
                      : 'text-[#687588] hover:text-[#98a4b5]'
                  }`}
                >
                  Expense
                </button>
                <button
                  type="button"
                  aria-pressed={editIsRefund}
                  onClick={() => setEditIsRefund(true)}
                  className={`rounded-lg py-1.5 text-xs font-medium transition ${
                    editIsRefund
                      ? 'bg-[#22c58b]/20 text-[#22c58b] ring-1 ring-[#22c58b]/40'
                      : 'text-[#687588] hover:text-[#98a4b5]'
                  }`}
                >
                  Refund / Credit
                </button>
              </div>
              <div>
                <label htmlFor="ed-merch" className="block text-xs font-medium text-[#98a4b5]">
                  Merchant
                </label>
                <input
                  id="ed-merch"
                  required
                  value={editMerchant}
                  onChange={(e) => setEditMerchant(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>
              <div className="grid grid-cols-2 gap-2.5">
                <div>
                  <label htmlFor="ed-amt" className="block text-xs font-medium text-[#98a4b5]">
                    Amount ({currency})
                  </label>
                  <input
                    id="ed-amt"
                    type="number"
                    step="0.01"
                    min="0.01"
                    required
                    value={editAmount}
                    onChange={(e) => setEditAmount(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm tabular-nums text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                  />
                </div>
                <div>
                  <label htmlFor="ed-cat" className="block text-xs font-medium text-[#98a4b5]">
                    Category
                  </label>
                  <select
                    id="ed-cat"
                    value={editCategory}
                    onChange={(e) => {
                      setEditCategory(e.target.value)
                      setEditCustomCategory('')
                    }}
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7]"
                  >
                    {Array.from(new Set([...availableCategories, editCategory])).map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <input
                placeholder="Or type a new custom category..."
                value={editCustomCategory}
                onChange={(e) => setEditCustomCategory(e.target.value)}
                className="w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
              />
              <label className="flex items-center justify-between rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-xs">
                <span className="text-[#98a4b5]">Joint Household Expense</span>
                <input
                  type="checkbox"
                  checked={editJoint}
                  onChange={(e) => setEditJoint(e.target.checked)}
                  className="h-4 w-4 accent-[#22c58b]"
                />
              </label>

              <div className="flex gap-2">
                <button
                  type="submit"
                  disabled={savingExp}
                  className="flex-1 rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] disabled:opacity-60"
                >
                  {savingExp ? 'Saving...' : 'Save Changes'}
                </button>
                {confirmDelExp ? (
                  <button
                    type="button"
                    onClick={() => {
                      void deleteExpense(editingExpense.id)
                      setEditingExpense(null)
                    }}
                    className="rounded-xl bg-[#f06464] px-3.5 py-2.5 text-xs font-semibold text-white"
                  >
                    Confirm
                  </button>
                ) : (
                  <button
                    type="button"
                    aria-label="Delete expense"
                    onClick={() => setConfirmDelExp(true)}
                    className="rounded-xl border border-[#f06464]/35 bg-[#f06464]/10 p-2.5 text-[#f06464] hover:bg-[#f06464]/20"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                )}
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
