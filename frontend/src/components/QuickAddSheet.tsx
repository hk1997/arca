import { useEffect, useState, type FormEvent } from 'react'
import { ArrowRightLeft, ReceiptText, Target, X } from 'lucide-react'
import { CURRENCY_SYMBOL } from '../data/mockData'
import { useArca } from '../state/arcaStore'

export function QuickAddSheet() {
  const {
    quickAddOpen,
    closeQuickAdd,
    quickAddMode,
    currency,
    accounts,
    goals,
    availableCategories,
    addExpense,
    addTransfer,
    addGoalContribution,
  } = useArca()

  const [mode, setMode] = useState<'expense' | 'transfer' | 'goal'>(quickAddMode)
  const [amount, setAmount] = useState('')
  const [merchant, setMerchant] = useState('')
  const [category, setCategory] = useState('Groceries')
  const [customCategory, setCustomCategory] = useState('')
  const [isJoint, setIsJoint] = useState(true)
  const [fromId, setFromId] = useState('')
  const [toId, setToId] = useState('')
  const [goalId, setGoalId] = useState('')

  // Fix stale-state bug: always sync mode & valid account/goal IDs when sheet opens or data refreshes
  useEffect(() => {
    if (!quickAddOpen) return
    setMode(quickAddMode)
    setFromId((prev) => (accounts.some((a) => a.id === prev) ? prev : (accounts[0]?.id ?? '')))
    setToId((prev) => {
      if (accounts.some((a) => a.id === prev)) return prev
      return accounts[1]?.id ?? accounts[0]?.id ?? ''
    })
    setGoalId((prev) => (goals.some((g) => g.id === prev) ? prev : (goals[0]?.id ?? '')))
  }, [quickAddOpen, quickAddMode, accounts, goals])

  if (!quickAddOpen) return null

  const selectedGoal = goals.find((g) => g.id === goalId)
  const isSelectedGoalLinked =
    selectedGoal &&
    ((selectedGoal.linkedAccountIds?.length ?? 0) > 0 ||
      (selectedGoal.linkedPortfolioIds?.length ?? 0) > 0)

  const canSubmit =
    mode === 'expense' ||
    (mode === 'transfer' && accounts.length >= 2 && Boolean(fromId) && Boolean(toId) && fromId !== toId) ||
    (mode === 'goal' && goals.length > 0 && Boolean(goalId))

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    const num = Number(amount)
    if (!Number.isFinite(num) || num <= 0 || !canSubmit) return

    if (mode === 'expense') {
      const finalCategory = customCategory.trim() || category
      addExpense({ merchant, category: finalCategory, amount: num, isJoint })
    } else if (mode === 'transfer') {
      addTransfer({ fromId, toId, amount: num, note: merchant })
    } else {
      addGoalContribution(goalId, num)
    }

    setAmount('')
    setMerchant('')
    setCustomCategory('')
    closeQuickAdd()
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Quick add entry"
      className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 backdrop-blur-xs sm:items-center sm:p-4"
    >
      <div className="max-h-[90dvh] w-full max-w-md overflow-y-auto rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold">Quick Add</h2>
          <button
            type="button"
            onClick={closeQuickAdd}
            aria-label="Close quick add"
            className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26] hover:text-[#f3f5f7]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Mode Switcher */}
        <div className="mt-4 grid grid-cols-3 gap-1.5 rounded-xl bg-[#090b0e] p-1">
          {(
            [
              { id: 'expense', label: 'Expense', icon: ReceiptText },
              { id: 'transfer', label: 'Transfer', icon: ArrowRightLeft },
              { id: 'goal', label: 'Goal', icon: Target },
            ] as const
          ).map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => setMode(id)}
              className={`flex items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-medium transition ${
                mode === id ? 'bg-[#171d26] text-[#f3f5f7]' : 'text-[#687588] hover:text-[#98a4b5]'
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          {/* Amount Input */}
          <div>
            <label htmlFor="qa-amount" className="block text-xs font-medium text-[#98a4b5]">
              Amount ({currency})
            </label>
            <div className="mt-1.5 flex items-center rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 focus-within:border-[#22c58b]">
              <span className="mr-2 text-lg font-semibold text-[#687588]">
                {CURRENCY_SYMBOL[currency]}
              </span>
              <input
                id="qa-amount"
                type="number"
                inputMode="decimal"
                step="0.01"
                min="0.01"
                required
                placeholder="0.00"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                className="w-full bg-transparent text-2xl font-semibold tabular-nums text-[#f3f5f7] outline-none placeholder:text-[#455061]"
              />
            </div>
          </div>

          {mode === 'expense' && (
            <>
              <div>
                <label htmlFor="qa-merchant" className="block text-xs font-medium text-[#98a4b5]">
                  Merchant / Note
                </label>
                <input
                  id="qa-merchant"
                  type="text"
                  placeholder="e.g. Waitrose, TfL, Coffee"
                  value={merchant}
                  onChange={(e) => setMerchant(e.target.value)}
                  className="mt-1.5 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>

              <div>
                <span className="block text-xs font-medium text-[#98a4b5]">Category</span>
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {availableCategories.slice(0, 12).map((cat) => (
                    <button
                      key={cat}
                      type="button"
                      onClick={() => {
                        setCategory(cat)
                        setCustomCategory('')
                      }}
                      className={`rounded-full px-3 py-1 text-xs font-medium transition ${
                        !customCategory && category === cat
                          ? 'bg-[#22c58b]/20 text-[#22c58b] ring-1 ring-[#22c58b]/40'
                          : 'bg-[#171d26] text-[#98a4b5] hover:text-[#f3f5f7]'
                      }`}
                    >
                      {cat}
                    </button>
                  ))}
                </div>
                <input
                  type="text"
                  placeholder="Or type custom category..."
                  value={customCategory}
                  onChange={(e) => setCustomCategory(e.target.value)}
                  className="mt-2 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>

              <label className="flex items-center justify-between rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-sm">
                <span className="text-[#98a4b5]">Split as Joint Household Expense</span>
                <input
                  type="checkbox"
                  checked={isJoint}
                  onChange={(e) => setIsJoint(e.target.checked)}
                  className="h-4 w-4 accent-[#22c58b]"
                />
              </label>
            </>
          )}

          {mode === 'transfer' && (
            accounts.length < 2 ? (
              <p className="rounded-xl border border-[#1f2733] bg-[#090b0e] p-3 text-xs text-[#98a4b5]">
                Add at least two accounts in Wealth to log transfers between them.
              </p>
            ) : (
              <div className="space-y-3">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label htmlFor="qa-from" className="block text-xs font-medium text-[#98a4b5]">
                      From Account
                    </label>
                    <select
                      id="qa-from"
                      value={fromId}
                      onChange={(e) => setFromId(e.target.value)}
                      className="mt-1.5 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2.5 text-sm text-[#f3f5f7]"
                    >
                      {accounts.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.name} ({a.currency})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="qa-to" className="block text-xs font-medium text-[#98a4b5]">
                      To Account
                    </label>
                    <select
                      id="qa-to"
                      value={toId}
                      onChange={(e) => setToId(e.target.value)}
                      className="mt-1.5 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2.5 text-sm text-[#f3f5f7]"
                    >
                      {accounts.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.name} ({a.currency})
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
                {fromId === toId && (
                  <p className="text-xs text-[#e5a54b]">
                    Choose two different accounts for a transfer.
                  </p>
                )}
                <div>
                  <label htmlFor="qa-note" className="block text-xs font-medium text-[#98a4b5]">
                    Note (optional)
                  </label>
                  <input
                    id="qa-note"
                    type="text"
                    placeholder="e.g. Monthly savings transfer"
                    value={merchant}
                    onChange={(e) => setMerchant(e.target.value)}
                    className="mt-1.5 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                  />
                </div>
              </div>
            )
          )}

          {mode === 'goal' && (
            goals.length === 0 ? (
              <p className="rounded-xl border border-[#1f2733] bg-[#090b0e] p-3 text-xs text-[#98a4b5]">
                No goals created yet. Open the Hub tab to create your first financial goal.
              </p>
            ) : (
              <div className="space-y-2.5">
                <div>
                  <label htmlFor="qa-goal" className="block text-xs font-medium text-[#98a4b5]">
                    Target Goal
                  </label>
                  <select
                    id="qa-goal"
                    value={goalId}
                    onChange={(e) => setGoalId(e.target.value)}
                    className="mt-1.5 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2.5 text-sm text-[#f3f5f7]"
                  >
                    {goals.map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.title}
                      </option>
                    ))}
                  </select>
                </div>
                {isSelectedGoalLinked && (
                  <p className="rounded-lg border border-[#38bdf8]/30 bg-[#38bdf8]/10 px-3 py-2 text-[11px] text-[#98a4b5]">
                    This goal is <strong className="text-[#38bdf8]">Auto-Linked</strong> to live
                    accounts/portfolios. Its displayed progress tracks those live balances
                    automatically.
                  </p>
                )}
              </div>
            )
          )}

          <button
            type="submit"
            disabled={!canSubmit}
            className="w-full rounded-xl bg-[#22c58b] py-3 text-sm font-semibold text-[#06130e] transition hover:bg-[#1eb37d] disabled:opacity-40"
          >
            {mode === 'expense'
              ? 'Save Expense'
              : mode === 'transfer'
                ? 'Log Transfer'
                : 'Add Contribution'}
          </button>
        </form>
      </div>
    </div>
  )
}
