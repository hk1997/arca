import { useMemo, useState, type FormEvent } from 'react'
import {
  ChevronLeft,
  ChevronRight,
  Loader2,
  Pencil,
  Plus,
  Search,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Upload,
  X,
} from 'lucide-react'
import { OwnerChip } from '../components/OwnerChip'
import { type ExpenseItem, convertCurrency, formatMoney } from '../data/mockData'
import { useArca } from '../state/arcaStore'

const ALL_CATEGORIES = [
  'Groceries',
  'Dining',
  'Shopping',
  'Transport',
  'Utilities',
  'Housing',
  'Travel',
  'Subscriptions',
  'Health',
  'Personal',
]

function formatMonthLabel(ym: string): string {
  const [y, m] = ym.split('-').map(Number)
  if (!y || !m) return ym
  return new Date(y, m - 1, 1).toLocaleDateString('en-GB', { month: 'long', year: 'numeric' })
}

export function SpendView() {
  const {
    expenses,
    rules,
    budget,
    currency,
    scope,
    categorizeExpense,
    updateExpense,
    deleteExpense,
    uploadExpensesCsv,
    createCategoryRule,
    deleteCategoryRule,
    saveBudget,
  } = useArca()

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
  const [query, setQuery] = useState('')
  const [csvStatus, setCsvStatus] = useState<string | null>(null)
  const [uploadingCsv, setUploadingCsv] = useState(false)
  const [csvModalOpen, setCsvModalOpen] = useState(false)
  const [csvIsJoint, setCsvIsJoint] = useState(false)

  // Budget Modal
  const [budgetOpen, setBudgetOpen] = useState(false)
  const [budgetInput, setBudgetInput] = useState('')
  const [savingBudget, setSavingBudget] = useState(false)

  // Expense Edit Modal
  const [editingExpense, setEditingExpense] = useState<ExpenseItem | null>(null)
  const [editMerchant, setEditMerchant] = useState('')
  const [editAmount, setEditAmount] = useState('')
  const [editCategory, setEditCategory] = useState('Groceries')
  const [editJoint, setEditJoint] = useState(false)
  const [confirmDelExp, setConfirmDelExp] = useState(false)
  const [savingExp, setSavingExp] = useState(false)

  // Regex Rules Drawer / Panel
  const [rulesOpen, setRulesOpen] = useState(false)
  const [newRulePattern, setNewRulePattern] = useState('')
  const [newRuleCategory, setNewRuleCategory] = useState('Groceries')
  const [savingRule, setSavingRule] = useState(false)

  const handleCsvChange = async (file: File | undefined) => {
    if (!file || uploadingCsv) return
    setUploadingCsv(true)
    try {
      const msg = await uploadExpensesCsv(file, csvIsJoint)
      setCsvStatus(msg)
      setCsvModalOpen(false)
    } catch (err: unknown) {
      setCsvStatus(err instanceof Error ? err.message : 'Upload failed')
    } finally {
      setUploadingCsv(false)
    }
  }

  // Show uncategorized items across ALL months (matches Home triage badge accurately!)
  const uncategorized = useMemo(
    () => expenses.filter((e) => e.uncategorized),
    [expenses],
  )

  const filtered = useMemo(() => {
    return expenses.filter((e) => {
      if (e.month !== month || e.uncategorized) return false
      if (filter === 'joint' && !e.isJoint) return false
      if (filter === 'personal' && e.isJoint) return false
      if (query.trim()) {
        const q = query.toLowerCase()
        return e.merchant.toLowerCase().includes(q) || e.category.toLowerCase().includes(q)
      }
      return true
    })
  }, [expenses, month, filter, query])

  const totalGbp = filtered.reduce((sum, e) => sum + e.amountGbp, 0)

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
    for (const item of filtered) {
      map.set(item.category, (map.get(item.category) ?? 0) + item.amountGbp)
    }
    return [...map.entries()].sort((a, b) => b[1] - a[1])
  }, [filtered])

  const openEditExpense = (item: ExpenseItem) => {
    setEditingExpense(item)
    setEditMerchant(item.merchant)
    setEditAmount(String(Number(convertCurrency(item.amountGbp, 'GBP', currency).toFixed(2))))
    setEditCategory(item.category)
    setEditJoint(item.isJoint)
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
        category: editCategory,
        isJoint: editJoint,
      })
      setEditingExpense(null)
    } finally {
      setSavingExp(false)
    }
  }

  const handleSaveBudget = async (e: FormEvent) => {
    e.preventDefault()
    if (savingBudget) return
    const num = Number(budgetInput)
    if (!Number.isFinite(num) || num < 0) return
    setSavingBudget(true)
    try {
      await saveBudget(num, budget.categoryLimitsGbp)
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

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Spending</h1>
          <p className="text-xs text-[#687588]">Household cashflow, budgets &amp; regex rules</p>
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
            onClick={() => setCsvModalOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#1f2733] bg-[#11151b] px-3 py-1.5 text-xs font-medium text-[#f3f5f7] hover:border-[#2d3848]"
          >
            {uploadingCsv ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin text-[#22c58b]" />
            ) : (
              <Upload className="h-3.5 w-3.5 text-[#22c58b]" />
            )}
            Import CSV
          </button>
        </div>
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
        <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold">Auto-Categorization Regex Rules</h2>
              <p className="text-[11px] text-[#687588]">
                Applied automatically on bank CSV import &amp; retro-applied to uncategorized items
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
              placeholder="Pattern e.g. TESCO|SAINSBURY"
              value={newRulePattern}
              onChange={(e) => setNewRulePattern(e.target.value)}
              className="min-w-[160px] flex-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-1.5 font-mono text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
            />
            <select
              value={newRuleCategory}
              onChange={(e) => setNewRuleCategory(e.target.value)}
              className="rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
            >
              {ALL_CATEGORIES.map((c) => (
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
            <ul className="divide-y divide-[#1f2733] rounded-lg border border-[#1f2733] bg-[#090b0e]">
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

      {/* Month Stepper + Total + MoM + Monthly Budget */}
      <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
        <div className="flex items-center justify-between">
          <button
            type="button"
            disabled={monthIdx === 0}
            onClick={() => setSelectedMonth(months[Math.max(0, monthIdx - 1)])}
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
            onClick={() => setSelectedMonth(months[Math.min(months.length - 1, monthIdx + 1)])}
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
                'No monthly budget target set'
              )}
            </span>
            <button
              type="button"
              onClick={() => {
                setBudgetInput(
                  budgetLimitGbp > 0
                    ? String(Math.round(convertCurrency(budgetLimitGbp, 'GBP', currency)))
                    : '',
                )
                setBudgetOpen(true)
              }}
              className="text-[11px] font-medium text-[#22c58b] hover:underline"
            >
              {budgetLimitGbp > 0 ? 'Edit Budget' : 'Set Budget'}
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
                  style={{ width: `${Math.min(100, budgetPct)}%` }}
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

      {/* Uncategorized Triage Queue (All Months) */}
      {uncategorized.length > 0 && (
        <section className="rounded-xl border border-[#e5a54b]/35 bg-[#11151b] p-4">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#e5a54b]">
            <Sparkles className="h-3.5 w-3.5" />
            Uncategorized Triage ({uncategorized.length})
          </div>
          <div className="mt-3 space-y-3">
            {uncategorized.map((item) => (
              <div key={item.id} className="rounded-lg border border-[#1f2733] bg-[#090b0e] p-3">
                <div className="flex items-center justify-between">
                  <div>
                    <p className="text-sm font-medium text-[#f3f5f7]">{item.merchant}</p>
                    <p className="text-xs text-[#687588]">
                      {item.date}
                      {item.month !== month && ` · ${formatMonthLabel(item.month)}`}
                    </p>
                  </div>
                  <span className="text-sm font-semibold tabular-nums">
                    {formatMoney(convertCurrency(item.amountGbp, 'GBP', currency), currency)}
                  </span>
                </div>
                <div className="mt-2.5 flex flex-wrap gap-1.5">
                  {ALL_CATEGORIES.map((cat) => (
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
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Category Breakdown */}
      {byCategory.length > 0 && (
        <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
          <h2 className="text-sm font-semibold">By Category</h2>
          <div className="mt-3 space-y-2.5">
            {byCategory.map(([cat, gbp]) => {
              const pct = totalGbp > 0 ? Math.round((gbp / totalGbp) * 100) : 0
              return (
                <div key={cat}>
                  <div className="flex justify-between text-xs">
                    <span className="font-medium text-[#f3f5f7]">{cat}</span>
                    <span className="tabular-nums text-[#98a4b5]">
                      {formatMoney(convertCurrency(gbp, 'GBP', currency), currency)} · {pct}%
                    </span>
                  </div>
                  <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-[#171d26]">
                    <div
                      className="h-full rounded-full bg-[#22c58b]"
                      style={{ width: `${Math.max(4, pct)}%` }}
                    />
                  </div>
                </div>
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
                      <p className="truncate text-sm font-medium text-[#f3f5f7]">{item.merchant}</p>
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
                    <span className="text-sm font-semibold tabular-nums">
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

      {/* Bank CSV Upload Modal (with Joint toggle) */}
      {csvModalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Import bank CSV"
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 sm:items-center sm:p-4"
        >
          <div className="w-full max-w-sm rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">Import Bank / Card CSV</h2>
              <button
                type="button"
                onClick={() => setCsvModalOpen(false)}
                aria-label="Close CSV import"
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <p className="mt-1 text-xs text-[#687588]">
              Auto-deduplicates re-uploads, skips refunds/credits on signed statements, and applies
              your {rules.length} regex rules.
            </p>
            <div className="mt-4 space-y-3.5">
              <label className="flex items-center justify-between rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-xs">
                <span className="text-[#98a4b5]">Mark imported rows as Joint Household</span>
                <input
                  type="checkbox"
                  checked={csvIsJoint}
                  onChange={(e) => setCsvIsJoint(e.target.checked)}
                  className="h-4 w-4 accent-[#22c58b]"
                />
              </label>
              <label className="flex w-full cursor-pointer items-center justify-center gap-2 rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] transition hover:bg-[#1eb37d]">
                <Upload className="h-4 w-4" />
                {uploadingCsv ? 'Importing...' : 'Choose CSV File'}
                <input
                  type="file"
                  accept=".csv,text/csv"
                  disabled={uploadingCsv}
                  className="sr-only"
                  onChange={(e) => {
                    void handleCsvChange(e.target.files?.[0])
                    e.target.value = ''
                  }}
                />
              </label>
            </div>
          </div>
        </div>
      )}

      {/* Set Monthly Budget Modal */}
      {budgetOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Set monthly budget"
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 sm:items-center sm:p-4"
        >
          <div className="w-full max-w-sm rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">Monthly Spend Budget</h2>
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
                  Target Monthly Limit ({currency})
                </label>
                <input
                  id="bud-lim"
                  type="number"
                  min="0"
                  step="10"
                  placeholder="e.g. 3000"
                  value={budgetInput}
                  onChange={(e) => setBudgetInput(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-sm tabular-nums text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
                <p className="mt-1 text-[11px] text-[#687588]">Enter 0 to remove the budget bar.</p>
              </div>
              <button
                type="submit"
                disabled={savingBudget}
                className="w-full rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] disabled:opacity-60"
              >
                {savingBudget ? 'Saving...' : 'Save Budget'}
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
                    onChange={(e) => setEditCategory(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7]"
                  >
                    {Array.from(new Set([...ALL_CATEGORIES, editCategory])).map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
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
