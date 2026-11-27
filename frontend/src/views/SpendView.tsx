import { useMemo, useState } from 'react'
import { ChevronLeft, ChevronRight, Loader2, Search, Sparkles, Upload } from 'lucide-react'
import { OwnerChip } from '../components/OwnerChip'
import { convertCurrency, formatMoney } from '../data/mockData'
import { useArca } from '../state/arcaStore'

const TRIAGE_CATS = ['Shopping', 'Dining', 'Groceries', 'Transport', 'Health']

function formatMonthLabel(ym: string): string {
  const [y, m] = ym.split('-').map(Number)
  if (!y || !m) return ym
  return new Date(y, m - 1, 1).toLocaleDateString('en-GB', { month: 'long', year: 'numeric' })
}

export function SpendView() {
  const { expenses, currency, scope, categorizeExpense, uploadExpensesCsv } = useArca()
  const months = useMemo(() => {
    const set = new Set<string>(expenses.map((e) => e.month).filter(Boolean))
    if (set.size === 0) set.add(new Date().toISOString().slice(0, 7))
    return [...set].sort()
  }, [expenses])

  const [selectedMonth, setSelectedMonth] = useState<string | null>(null)
  const month =
    selectedMonth && months.includes(selectedMonth) ? selectedMonth : months[months.length - 1]
  const monthIdx = Math.max(0, months.indexOf(month))

  const [filter, setFilter] = useState<'all' | 'joint' | 'personal'>('all')
  const [query, setQuery] = useState('')
  const [csvStatus, setCsvStatus] = useState<string | null>(null)
  const [uploadingCsv, setUploadingCsv] = useState(false)

  const handleCsvChange = async (file: File | undefined) => {
    if (!file || uploadingCsv) return
    setUploadingCsv(true)
    try {
      const msg = await uploadExpensesCsv(file)
      setCsvStatus(msg)
    } catch (err: unknown) {
      setCsvStatus(err instanceof Error ? err.message : 'Upload failed')
    } finally {
      setUploadingCsv(false)
    }
  }

  const uncategorized = useMemo(
    () => expenses.filter((e) => e.uncategorized && e.month === month),
    [expenses, month],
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

  const byCategory = useMemo(() => {
    const map = new Map<string, number>()
    for (const item of filtered) {
      map.set(item.category, (map.get(item.category) ?? 0) + item.amountGbp)
    }
    return [...map.entries()].sort((a, b) => b[1] - a[1])
  }, [filtered])

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Spending</h1>
          <p className="text-xs text-[#687588]">Household &amp; personal cashflow with regex rules</p>
        </div>
        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-[#1f2733] bg-[#11151b] px-3 py-1.5 text-xs font-medium text-[#f3f5f7] hover:border-[#2d3848]">
          {uploadingCsv ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin text-[#22c58b]" />
          ) : (
            <Upload className="h-3.5 w-3.5 text-[#22c58b]" />
          )}
          {uploadingCsv ? 'Importing...' : 'Import CSV'}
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

      {csvStatus && (
        <div
          role="status"
          className="rounded-xl border border-[#22c58b]/30 bg-[#22c58b]/10 px-4 py-3 text-xs text-[#f3f5f7]"
        >
          {csvStatus}
        </div>
      )}

      {/* Month Stepper + Total */}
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
            <p className="mt-0.5 text-2xl font-semibold tabular-nums">
              {formatMoney(convertCurrency(totalGbp, 'GBP', currency), currency)}
            </p>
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

        <div className="mt-4 flex gap-1.5">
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

      {/* Uncategorized Triage Queue */}
      {uncategorized.length > 0 && (
        <section className="rounded-xl border border-[#e5a54b]/35 bg-[#11151b] p-4">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#e5a54b]">
            <Sparkles className="h-3.5 w-3.5" />
            Uncategorized Triage ({uncategorized.length})
          </div>
          <div className="mt-3 space-y-3">
            {uncategorized.map((item) => (
              <div
                key={item.id}
                className="rounded-lg border border-[#1f2733] bg-[#090b0e] p-3"
              >
                <div className="flex items-center justify-between">
                  <div>
                    <p className="text-sm font-medium text-[#f3f5f7]">{item.merchant}</p>
                    <p className="text-xs text-[#687588]">{item.date}</p>
                  </div>
                  <span className="text-sm font-semibold tabular-nums">
                    {formatMoney(convertCurrency(item.amountGbp, 'GBP', currency), currency)}
                  </span>
                </div>
                <div className="mt-2.5 flex flex-wrap gap-1.5">
                  {TRIAGE_CATS.map((cat) => (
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

      {/* Search + Expense Feed */}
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
          <p className="py-8 text-center text-xs text-[#687588]">No matching expenses for this view.</p>
        ) : (
          <ul className="mt-3 divide-y divide-[#1f2733]">
            {filtered.map((item) => (
              <li key={item.id} className="flex items-center justify-between py-3">
                <div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <p className="text-sm font-medium text-[#f3f5f7]">{item.merchant}</p>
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
                <span className="text-sm font-semibold tabular-nums">
                  {formatMoney(convertCurrency(item.amountGbp, 'GBP', currency), currency)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
