import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { ArrowRightLeft, Camera, ChevronRight, Loader2, Plus, Trash2, TrendingUp, Upload, X } from 'lucide-react'
import { OwnerChip } from '../components/OwnerChip'
import { SparklineChart } from '../components/SparklineChart'
import {
  type AccountItem,
  type AccountTransaction,
  type CommodityType,
  type CurrencyCode,
  NET_WORTH_SERIES,
  convertCurrency,
  formatMoney,
  formatRelativeFreshness,
  getCommodityUnitPrice,
} from '../data/mockData'
import { useArca } from '../state/arcaStore'

const CLASS_LABEL: Record<AccountItem['accountClass'], string> = {
  cash: 'Cash & Savings',
  brokerage: 'Investments',
  gold: 'Commodities & Gold',
  pension: 'Pension',
  property: 'Property',
  credit_card: 'Credit Cards',
  loan: 'Loans',
}

const COMMODITY_OPTIONS: Array<{ id: CommodityType; label: string; short: string }> = [
  { id: 'gold_24k', label: 'Physical Gold · 24K (99.9%)', short: '24K Gold' },
  { id: 'gold_22k', label: 'Physical Gold · 22K (91.6%)', short: '22K Gold' },
  { id: 'gold_18k', label: 'Physical Gold · 18K (75.0%)', short: '18K Gold' },
  { id: 'silver', label: 'Physical Silver (99.9%)', short: 'Silver' },
]

export function WealthView() {
  const {
    mode,
    accounts,
    syncedEquityPortfolios,
    equitiesTotalInCurrency,
    commodityPrices,
    netWorthHistory,
    currency,
    scope,
    assetsInCurrency,
    liabilitiesInCurrency,
    netWorthInCurrency,
    openQuickAdd,
    openPortfolioInInvest,
    createAccount,
    updateAccount,
    deleteAccount,
    loadAccountTransactions,
    addAccountTransaction,
    uploadAccountStatementCsv,
    runAutomationNow,
    backfillNetWorthHistory,
  } = useArca()

  const [subTab, setSubTab] = useState<'accounts' | 'history'>('accounts')
  const [selectedAccount, setSelectedAccount] = useState<AccountItem | null>(null)
  const [selectedTxns, setSelectedTxns] = useState<AccountTransaction[]>([])
  const [loadingTxns, setLoadingTxns] = useState(false)
  const [editName, setEditName] = useState('')
  const [editInst, setEditInst] = useState('')
  const [editClass, setEditClass] = useState<AccountItem['accountClass']>('cash')
  const [editCurrency, setEditCurrency] = useState<CurrencyCode>('GBP')
  const [editBalance, setEditBalance] = useState('')
  const [editCommodityType, setEditCommodityType] = useState<CommodityType>('gold_22k')
  const [editWeightGrams, setEditWeightGrams] = useState('')
  const [editCostBasis, setEditCostBasis] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [savingEdit, setSavingEdit] = useState(false)

  // Manual ledger entry + statement CSV import inside drawer
  const [txOpen, setTxOpen] = useState(false)
  const [txType, setTxType] = useState<'income' | 'expense'>('income')
  const [txAmount, setTxAmount] = useState('')
  const [txDesc, setTxDesc] = useState('')
  const [txCat, setTxCat] = useState('Salary')
  const [savingTx, setSavingTx] = useState(false)
  const [uploadingStmt, setUploadingStmt] = useState(false)
  const [applyStmtBalance, setApplyStmtBalance] = useState(false)
  const [stmtStatus, setStmtStatus] = useState<string | null>(null)

  const [addOpen, setAddOpen] = useState(false)
  const [savingAcc, setSavingAcc] = useState(false)
  const [accError, setAccError] = useState<string | null>(null)
  const [newName, setNewName] = useState('')
  const [newInst, setNewInst] = useState('')
  const [newClassification, setNewClassification] = useState<'asset' | 'liability'>('asset')
  const [newClass, setNewClass] = useState<AccountItem['accountClass']>('cash')
  const [newCurrency, setNewCurrency] = useState<CurrencyCode>('GBP')
  const [newBalance, setNewBalance] = useState('')
  const [newCommodityType, setNewCommodityType] = useState<CommodityType>('gold_22k')
  const [newWeightGrams, setNewWeightGrams] = useState('')
  const [newCostBasis, setNewCostBasis] = useState('')

  useEffect(() => {
    if (!selectedAccount) return
    setEditName(selectedAccount.name)
    setEditInst(selectedAccount.institution)
    setEditClass(selectedAccount.accountClass)
    setEditCurrency(selectedAccount.currency)
    setEditBalance(String(selectedAccount.balance))
    setEditCommodityType(selectedAccount.commodityType ?? 'gold_22k')
    setEditWeightGrams(
      selectedAccount.weightGrams !== undefined ? String(selectedAccount.weightGrams) : '',
    )
    setEditCostBasis(
      selectedAccount.costBasis !== undefined ? String(selectedAccount.costBasis) : '',
    )
    setConfirmDelete(false)
    setTxOpen(false)
    setStmtStatus(null)
    setApplyStmtBalance(false)
    setLoadingTxns(true)
    void loadAccountTransactions(selectedAccount.id)
      .then(setSelectedTxns)
      .catch(() => setSelectedTxns([]))
      .finally(() => setLoadingTxns(false))
  }, [selectedAccount, loadAccountTransactions])

  const grouped = useMemo(() => {
    const map = new Map<string, { items: AccountItem[]; total: number; isLiability: boolean }>()
    for (const item of accounts) {
      const key = CLASS_LABEL[item.accountClass] || 'Other'
      const val = convertCurrency(item.balance, item.currency, currency)
      const entry = map.get(key) ?? {
        items: [],
        total: 0,
        isLiability: item.classification === 'liability',
      }
      entry.items.push(item)
      entry.total += val
      map.set(key, entry)
    }
    return Array.from(map.entries()).map(([name, data]) => ({
      name,
      items: data.items.sort(
        (a, b) =>
          convertCurrency(b.balance, b.currency, currency) -
          convertCurrency(a.balance, a.currency, currency),
      ),
      total: data.total,
      isLiability: data.isLiability,
    }))
  }, [accounts, currency])

  const allocationSlices = useMemo(() => {
    if (assetsInCurrency <= 0) return []
    const byClass: Record<string, number> = {
      equities: equitiesTotalInCurrency,
      property: 0,
      gold: 0,
      cash: 0,
      pension: 0,
    }
    for (const acc of accounts) {
      if (acc.classification !== 'asset') continue
      const v = convertCurrency(acc.balance, acc.currency, currency)
      if (acc.accountClass === 'property') byClass.property += v
      else if (acc.accountClass === 'gold') byClass.gold += v
      else if (acc.accountClass === 'pension') byClass.pension += v
      else byClass.cash += v
    }
    return [
      { label: 'Equities (Live)', value: byClass.equities, color: '#22c58b' },
      { label: 'Property', value: byClass.property, color: '#38bdf8' },
      { label: 'Gold & Commodities', value: byClass.gold, color: '#f59e0b' },
      { label: 'Cash & Savings', value: byClass.cash, color: '#eab308' },
      { label: 'Pension', value: byClass.pension, color: '#a78bfa' },
    ]
      .filter((s) => s.value > 0)
      .map((s) => ({ ...s, pct: (s.value / assetsInCurrency) * 100 }))
  }, [accounts, equitiesTotalInCurrency, assetsInCurrency, currency])

  const totalAccountCount = accounts.length + syncedEquityPortfolios.length

  const historyChart = useMemo(() => {
    if (mode !== 'live') {
      const s = NET_WORTH_SERIES['1Y']
      const scaleFactor = scope === 'household' ? 1 : 0.82
      return {
        labels: s.labels,
        values: s.valuesGbp.map((v) => convertCurrency(v * scaleFactor, 'GBP', currency)),
        hasTrend: true,
      }
    }
    if (netWorthHistory.length < 2) {
      return { labels: [], values: [], hasTrend: false }
    }
    const lastHhGbp = netWorthHistory[netWorthHistory.length - 1]?.netWorthGbp || 0
    const currentGbp = convertCurrency(netWorthInCurrency, currency, 'GBP')
    const scale = scope === 'solo' && lastHhGbp > 0 ? currentGbp / lastHhGbp : 1
    return {
      labels: netWorthHistory.map((p) => p.date.slice(5)),
      values: netWorthHistory.map((p, idx) =>
        idx === netWorthHistory.length - 1
          ? netWorthInCurrency
          : convertCurrency(p.netWorthGbp * scale, 'GBP', currency),
      ),
      hasTrend: true,
    }
  }, [mode, netWorthHistory, currency, scope, netWorthInCurrency])

  const handleCreateAccount = async (e: FormEvent) => {
    e.preventDefault()
    if (!newName.trim() || savingAcc) return
    const isGold = newClass === 'gold'
    const grams = Number(newWeightGrams)
    if (isGold && (!Number.isFinite(grams) || grams <= 0)) {
      setAccError('Enter a valid weight in grams (> 0) for physical gold/silver.')
      return
    }
    setSavingAcc(true)
    setAccError(null)
    try {
      const unitPx = isGold ? getCommodityUnitPrice(newCommodityType, newCurrency, commodityPrices) : 0
      await createAccount({
        name: newName,
        institution: newInst || (isGold ? 'Physical Bullion / Jewellery' : ''),
        classification: isGold ? 'asset' : newClassification,
        accountClass: newClass,
        balance: isGold ? Number((grams * unitPx).toFixed(2)) : Number(newBalance) || 0,
        currency: newCurrency,
        ...(isGold
          ? {
              commodityType: newCommodityType,
              weightGrams: grams,
              ...(Number(newCostBasis) > 0 ? { costBasis: Number(newCostBasis) } : {}),
            }
          : {}),
      })
      setNewName('')
      setNewInst('')
      setNewBalance('')
      setNewWeightGrams('')
      setNewCostBasis('')
      setAddOpen(false)
    } catch (err: unknown) {
      setAccError(err instanceof Error ? err.message : 'Failed to save account')
    } finally {
      setSavingAcc(false)
    }
  }

  const handleSaveAccountEdits = async (e: FormEvent) => {
    e.preventDefault()
    if (!selectedAccount || savingEdit) return
    const isGold = editClass === 'gold'
    const grams = Number(editWeightGrams)
    const val = isGold
      ? Number((grams * getCommodityUnitPrice(editCommodityType, editCurrency, commodityPrices)).toFixed(2))
      : Number(editBalance)
    if (isGold && (!Number.isFinite(grams) || grams <= 0)) return
    if (!isGold && !Number.isFinite(val)) return
    setSavingEdit(true)
    try {
      const costNum = Number(editCostBasis)
      await updateAccount(selectedAccount.id, {
        name: editName.trim() || selectedAccount.name,
        institution: editInst.trim(),
        accountClass: editClass,
        currency: editCurrency,
        balance: val,
        ...(isGold
          ? {
              commodityType: editCommodityType,
              weightGrams: grams,
              ...(Number.isFinite(costNum) && costNum >= 0 && editCostBasis.trim() !== ''
                ? { costBasis: costNum }
                : {}),
            }
          : {}),
      })
      setSelectedAccount({
        ...selectedAccount,
        name: editName.trim() || selectedAccount.name,
        institution: editInst.trim(),
        accountClass: editClass,
        currency: editCurrency,
        balance: val,
        commodityType: isGold ? editCommodityType : selectedAccount.commodityType,
        weightGrams: isGold ? grams : selectedAccount.weightGrams,
        costBasis:
          isGold && Number.isFinite(costNum) && editCostBasis.trim() !== ''
            ? costNum
            : selectedAccount.costBasis,
        updatedAt: new Date().toISOString(),
        updatedLabel: isGold ? 'Live spot' : 'Updated today',
      })
    } finally {
      setSavingEdit(false)
    }
  }

  const handleAddLedgerEntry = async (e: FormEvent) => {
    e.preventDefault()
    if (!selectedAccount || savingTx) return
    const num = Number(txAmount)
    if (!Number.isFinite(num) || num <= 0) return
    setSavingTx(true)
    try {
      await addAccountTransaction(selectedAccount.id, {
        amount: num,
        type: txType,
        category: txCat,
        description: txDesc.trim() || txCat,
      })
      const delta = txType === 'income' ? num : -num
      const nextBal = Number((selectedAccount.balance + delta).toFixed(2))
      setEditBalance(String(nextBal))
      setSelectedAccount({ ...selectedAccount, balance: nextBal })
      const updatedTxns = await loadAccountTransactions(selectedAccount.id)
      setSelectedTxns(updatedTxns)
      setTxAmount('')
      setTxDesc('')
      setTxOpen(false)
    } finally {
      setSavingTx(false)
    }
  }

  const handleImportStatementCsv = async (file: File | undefined) => {
    if (!selectedAccount || !file || uploadingStmt) return
    setUploadingStmt(true)
    setStmtStatus(null)
    try {
      const msg = await uploadAccountStatementCsv(selectedAccount.id, file, applyStmtBalance)
      setStmtStatus(msg)
      const refreshed = await loadAccountTransactions(selectedAccount.id)
      setSelectedTxns(refreshed)
    } catch (err: unknown) {
      setStmtStatus(err instanceof Error ? err.message : 'Statement import failed')
    } finally {
      setUploadingStmt(false)
    }
  }

  const ledgerStats = useMemo(() => {
    let totalIn = 0
    let totalOut = 0
    let interest = 0
    for (const tx of selectedTxns) {
      if (tx.amount >= 0) totalIn += tx.amount
      else totalOut += Math.abs(tx.amount)
      if (tx.category.toLowerCase() === 'interest') interest += tx.amount
    }
    return { totalIn, totalOut, interest }
  }, [selectedTxns])

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Wealth &amp; Accounts</h1>
          <p className="text-xs text-[#687588]">
            Live-synced equity portfolios + multi-currency cash &amp; property
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => openQuickAdd('transfer')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#1f2733] bg-[#11151b] px-3 py-1.5 text-xs font-medium text-[#f3f5f7] hover:border-[#2d3848]"
          >
            <ArrowRightLeft className="h-3.5 w-3.5 text-[#22c58b]" />
            Transfer
          </button>
          <button
            type="button"
            onClick={() => setAddOpen(true)}
            className="inline-flex items-center gap-1 rounded-lg bg-[#22c58b] px-3 py-1.5 text-xs font-semibold text-[#06130e] transition hover:bg-[#1eb37d]"
          >
            <Plus className="h-3.5 w-3.5" />
            Add Account
          </button>
        </div>
      </div>

      {/* Summary Strip */}
      <div className="grid grid-cols-3 gap-2.5">
        <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
          <p className="text-[11px] text-[#687588]">Net Worth</p>
          <p className="mt-1 text-base font-semibold tabular-nums sm:text-lg">
            {formatMoney(netWorthInCurrency, currency, { compact: true })}
          </p>
        </div>
        <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
          <p className="text-[11px] text-[#687588]">Assets</p>
          <p className="mt-1 text-base font-semibold tabular-nums text-[#22c58b] sm:text-lg">
            {formatMoney(assetsInCurrency, currency, { compact: true })}
          </p>
        </div>
        <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
          <p className="text-[11px] text-[#687588]">Liabilities</p>
          <p className="mt-1 text-base font-semibold tabular-nums text-[#f06464] sm:text-lg">
            {formatMoney(liabilitiesInCurrency, currency, { compact: true })}
          </p>
        </div>
      </div>

      {/* Asset Allocation Bar */}
      {allocationSlices.length > 0 && (
        <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-[#98a4b5]">Asset Allocation</span>
            <span className="tabular-nums text-[#687588]">
              {formatMoney(assetsInCurrency, currency, { compact: true })} total
            </span>
          </div>
          <div className="mt-2.5 flex h-2.5 w-full overflow-hidden rounded-full bg-[#171d26]">
            {allocationSlices.map((sl) => (
              <div
                key={sl.label}
                style={{ width: `${sl.pct}%`, backgroundColor: sl.color }}
                title={`${sl.label}: ${sl.pct.toFixed(1)}%`}
                className="h-full border-r border-[#090b0e] last:border-r-0"
              />
            ))}
          </div>
          <div className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1 text-[11px] tabular-nums">
            {allocationSlices.map((sl) => (
              <span key={sl.label} className="inline-flex items-center gap-1.5 text-[#98a4b5]">
                <span className="h-2 w-2 rounded-full" style={{ backgroundColor: sl.color }} />
                <span>{sl.label}</span>
                <strong className="text-[#f3f5f7]">{sl.pct.toFixed(0)}%</strong>
              </span>
            ))}
          </div>
        </section>
      )}

      {/* Segmented Switch */}
      <div className="grid grid-cols-2 gap-1 rounded-xl bg-[#11151b] p-1 ring-1 ring-[#1f2733]">
        <button
          type="button"
          onClick={() => setSubTab('accounts')}
          className={`rounded-lg py-2 text-xs font-semibold transition ${
            subTab === 'accounts' ? 'bg-[#171d26] text-[#f3f5f7]' : 'text-[#687588]'
          }`}
        >
          Accounts ({totalAccountCount})
        </button>
        <button
          type="button"
          onClick={() => setSubTab('history')}
          className={`rounded-lg py-2 text-xs font-semibold transition ${
            subTab === 'history' ? 'bg-[#171d26] text-[#f3f5f7]' : 'text-[#687588]'
          }`}
        >
          Net Worth Trend
        </button>
      </div>

      {subTab === 'accounts' ? (
        totalAccountCount === 0 ? (
          <section className="rounded-xl border border-dashed border-[#2d3848] bg-[#11151b] p-8 text-center">
            <p className="text-sm font-medium text-[#f3f5f7]">No accounts added yet</p>
            <p className="mt-1 text-xs text-[#687588]">
              Add bank accounts, property, or cards — stock portfolios auto-sync from Invest.
            </p>
            <button
              type="button"
              onClick={() => setAddOpen(true)}
              className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-[#22c58b] px-4 py-2 text-xs font-semibold text-[#06130e]"
            >
              <Plus className="h-3.5 w-3.5" />
              Add Your First Account
            </button>
          </section>
        ) : (
          <div className="space-y-4">
            {/* Live Auto-Synced Equity Portfolios */}
            {syncedEquityPortfolios.length > 0 && (
              <section className="rounded-xl border border-[#1f2733] bg-[#11151b]">
                <div className="flex items-center justify-between border-b border-[#1f2733] px-4 py-2.5">
                  <div className="flex items-center gap-2">
                    <TrendingUp className="h-3.5 w-3.5 text-[#22c58b]" />
                    <span className="text-xs font-semibold uppercase tracking-wider text-[#98a4b5]">
                      Equity Portfolios
                    </span>
                    <span className="inline-flex items-center gap-1 rounded-full bg-[#22c58b]/12 px-2 py-0.5 text-[10px] font-semibold text-[#22c58b]">
                      <span className="h-1.5 w-1.5 rounded-full bg-[#22c58b]" />
                      Auto-Synced
                    </span>
                  </div>
                  <span className="text-xs font-semibold tabular-nums text-[#f3f5f7]">
                    {formatMoney(equitiesTotalInCurrency, currency)}
                    {assetsInCurrency > 0 && (
                      <span className="ml-1.5 font-normal text-[#687588]">
                        ({((equitiesTotalInCurrency / assetsInCurrency) * 100).toFixed(0)}%)
                      </span>
                    )}
                  </span>
                </div>
                <ul className="divide-y divide-[#1f2733]">
                  {syncedEquityPortfolios.map((port) => (
                    <li key={port.portfolioId}>
                      <button
                        type="button"
                        onClick={() => openPortfolioInInvest(port.portfolioId)}
                        className="flex w-full items-center justify-between px-4 py-3 text-left transition hover:bg-[#171d26]/60"
                      >
                        <div className="min-w-0 pr-3">
                          <div className="flex flex-wrap items-center gap-2">
                            <p className="truncate text-sm font-medium text-[#f3f5f7]">
                              {port.name}
                            </p>
                            {scope === 'household' && (
                              <OwnerChip name={port.ownerName} isMe={port.owner === 'me'} />
                            )}
                          </div>
                          <p className="text-xs text-[#687588]">
                            {port.broker} · {port.holdingsCount}{' '}
                            {port.holdingsCount === 1 ? 'stock' : 'stocks'} · Live quotes
                          </p>
                        </div>
                        <div className="flex shrink-0 items-center gap-2">
                          <div className="text-right tabular-nums">
                            <p className="text-sm font-semibold text-[#f3f5f7]">
                              {formatMoney(port.valueInCurrency, currency)}
                            </p>
                            <span
                              className={`inline-block rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${
                                port.pnlPct >= 0
                                  ? 'bg-[#22c58b]/15 text-[#22c58b]'
                                  : 'bg-[#f06464]/15 text-[#f06464]'
                              }`}
                            >
                              {port.pnlPct >= 0 ? '+' : ''}
                              {port.pnlPct.toFixed(1)}%
                            </span>
                          </div>
                          <ChevronRight className="h-4 w-4 text-[#687588]" />
                        </div>
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {/* Cash, Commodities & Gold, Property, Pension, Liabilities */}
            {grouped.map((group) => {
              const isGoldGroup = group.name === CLASS_LABEL.gold
              return (
              <section key={group.name} className="rounded-xl border border-[#1f2733] bg-[#11151b]">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1f2733] px-4 py-2.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold uppercase tracking-wider text-[#687588]">
                      {group.name}
                    </span>
                    {isGoldGroup && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-[#f59e0b]/15 px-2 py-0.5 text-[10px] font-semibold tabular-nums text-[#f59e0b]">
                        24K {formatMoney(getCommodityUnitPrice('gold_24k', currency, commodityPrices), currency)}/g · 22K{' '}
                        {formatMoney(getCommodityUnitPrice('gold_22k', currency, commodityPrices), currency)}/g
                      </span>
                    )}
                  </div>
                  <span
                    className={`text-xs font-semibold tabular-nums ${
                      group.isLiability ? 'text-[#f06464]' : 'text-[#f3f5f7]'
                    }`}
                  >
                    {group.isLiability ? '-' : ''}
                    {formatMoney(group.total, currency)}
                    {!group.isLiability && assetsInCurrency > 0 && (
                      <span className="ml-1.5 font-normal text-[#687588]">
                        ({((group.total / assetsInCurrency) * 100).toFixed(0)}%)
                      </span>
                    )}
                  </span>
                </div>
                <ul className="divide-y divide-[#1f2733]">
                  {group.items.map((acc) => {
                    const converted = convertCurrency(acc.balance, acc.currency, currency)
                    const isLiability = acc.classification === 'liability'
                    const isGoldItem = acc.accountClass === 'gold' && Boolean(acc.commodityType)
                    const freshness = formatRelativeFreshness(acc.updatedAt, acc.updatedLabel)
                    const cOpt = acc.commodityType
                      ? COMMODITY_OPTIONS.find((o) => o.id === acc.commodityType)
                      : null
                    const liveUnit = acc.commodityType
                      ? getCommodityUnitPrice(acc.commodityType, currency, commodityPrices)
                      : 0
                    const costInCurr =
                      acc.costBasis !== undefined && acc.costBasis > 0
                        ? convertCurrency(acc.costBasis, acc.currency, currency)
                        : null
                    const goldGainPct =
                      costInCurr && costInCurr > 0
                        ? ((converted - costInCurr) / costInCurr) * 100
                        : null
                    return (
                      <li key={acc.id}>
                        <button
                          type="button"
                          onClick={() => setSelectedAccount(acc)}
                          className="flex w-full items-center justify-between px-4 py-3 text-left transition hover:bg-[#171d26]/60"
                        >
                          <div className="min-w-0 pr-3">
                            <div className="flex flex-wrap items-center gap-2">
                              <p className="truncate text-sm font-medium text-[#f3f5f7]">
                                {acc.name}
                              </p>
                              {scope === 'household' && (
                                <OwnerChip name={acc.ownerName} isMe={acc.owner === 'me'} />
                              )}
                              {isGoldItem && (
                                <span className="rounded-full bg-[#f59e0b]/15 px-1.5 py-0.5 text-[10px] font-semibold text-[#f59e0b]">
                                  {cOpt?.short ?? 'Gold'} · Live
                                </span>
                              )}
                              {!isGoldItem && freshness.isStale && (
                                <span className="rounded-full bg-[#e5a54b]/15 px-1.5 py-0.5 text-[10px] font-semibold text-[#e5a54b]">
                                  Needs update
                                </span>
                              )}
                            </div>
                            <p className="text-xs text-[#687588] tabular-nums">
                              {isGoldItem && acc.weightGrams
                                ? `${Number(acc.weightGrams.toFixed(2))} g @ ${formatMoney(liveUnit, currency)}/g${acc.institution ? ` · ${acc.institution}` : ''}`
                                : `${acc.institution} · ${freshness.label}`}
                            </p>
                          </div>
                          <div className="flex shrink-0 items-center gap-2">
                            <div className="text-right tabular-nums">
                              <p
                                className={`text-sm font-semibold ${
                                  isLiability ? 'text-[#f06464]' : 'text-[#f3f5f7]'
                                }`}
                              >
                                {isLiability ? '-' : ''}
                                {formatMoney(converted, currency)}
                              </p>
                              {goldGainPct !== null ? (
                                <span
                                  className={`inline-block rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${
                                    goldGainPct >= 0
                                      ? 'bg-[#22c58b]/15 text-[#22c58b]'
                                      : 'bg-[#f06464]/15 text-[#f06464]'
                                  }`}
                                >
                                  {goldGainPct >= 0 ? '+' : ''}
                                  {goldGainPct.toFixed(1)}%
                                </span>
                              ) : (
                                acc.currency !== currency && (
                                  <p className="text-[11px] text-[#687588]">
                                    {formatMoney(acc.balance, acc.currency)}
                                  </p>
                                )
                              )}
                            </div>
                            <ChevronRight className="h-4 w-4 text-[#687588]" />
                          </div>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </section>
              )
            })}
          </div>
        )
      ) : (
        <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-5">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold">Nightly Net Worth Snapshots</h2>
              <p className="mt-0.5 text-xs text-[#687588]">
                Captured automatically every night at 23:59 UTC via EventBridge → DynamoDB
              </p>
            </div>
            <div className="flex items-center gap-2">
              {netWorthHistory.length < 3 && (
                <button
                  type="button"
                  onClick={() => void backfillNetWorthHistory(12)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#22c58b] px-3 py-1.5 text-xs font-semibold text-[#06130e] hover:bg-[#1eb37d]"
                >
                  Build 12M History
                </button>
              )}
              <button
                type="button"
                onClick={() => runAutomationNow('nightly_snapshot')}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-1.5 text-xs font-medium text-[#22c58b] hover:border-[#22c58b]/40"
              >
                <Camera className="h-3.5 w-3.5" />
                Capture Snapshot
              </button>
            </div>
          </div>
          <div className="mt-4">
            {historyChart.hasTrend ? (
              <SparklineChart
                labels={historyChart.labels}
                series={[
                  { label: 'Net Worth', values: historyChart.values, color: '#22c58b', fill: true },
                ]}
                formatY={(v) => formatMoney(v, currency, { compact: true })}
                height={180}
                ariaLabel="Net worth snapshot history"
              />
            ) : (
              <div className="rounded-xl border border-dashed border-[#273140] bg-[#090b0e] p-6 text-center text-xs text-[#98a4b5]">
                <p className="font-medium text-[#f3f5f7]">
                  Current live snapshot: {formatMoney(netWorthInCurrency, currency)}
                </p>
                <p className="mt-1 text-[#687588]">
                  {netWorthHistory.length === 1
                    ? `First snapshot recorded on ${netWorthHistory[0].date}. Your trend line will plot automatically as nightly snapshots accumulate.`
                    : 'Click "Capture Snapshot" above to record today’s baseline into DynamoDB.'}
                </p>
              </div>
            )}
          </div>
        </section>
      )}

      {/* Add Account Modal */}
      {addOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Add new account"
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 sm:items-center sm:p-4"
        >
          <div className="w-full max-w-md rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">Add Account</h2>
              <button
                type="button"
                onClick={() => setAddOpen(false)}
                aria-label="Close add account"
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <p className="mt-1 text-[11px] text-[#687588]">
              Equity portfolios auto-sync from the Invest tab — add bank, savings, property, or
              credit accounts here.
            </p>

            <form onSubmit={(e) => void handleCreateAccount(e)} className="mt-4 space-y-3.5">
              <div>
                <label htmlFor="acc-name" className="block text-xs font-medium text-[#98a4b5]">
                  Account Name
                </label>
                <input
                  id="acc-name"
                  required
                  placeholder="e.g. Monzo Savings, Amex Gold, Vanguard Pension"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>

              <div>
                <label htmlFor="acc-inst" className="block text-xs font-medium text-[#98a4b5]">
                  Institution / Note (optional)
                </label>
                <input
                  id="acc-inst"
                  placeholder="e.g. HSBC UK, SBI, Revolut"
                  value={newInst}
                  onChange={(e) => setNewInst(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="acc-type" className="block text-xs font-medium text-[#98a4b5]">
                    Type
                  </label>
                  <select
                    id="acc-type"
                    value={newClassification}
                    onChange={(e) => setNewClassification(e.target.value as 'asset' | 'liability')}
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2.5 text-sm text-[#f3f5f7]"
                  >
                    <option value="asset">Asset</option>
                    <option value="liability">Liability</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="acc-class" className="block text-xs font-medium text-[#98a4b5]">
                    Category
                  </label>
                  <select
                    id="acc-class"
                    value={newClass}
                    onChange={(e) => setNewClass(e.target.value as AccountItem['accountClass'])}
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2.5 text-sm text-[#f3f5f7]"
                  >
                    <option value="cash">Cash &amp; Savings</option>
                    <option value="gold">Commodities (Physical Gold / Silver)</option>
                    <option value="pension">Pension</option>
                    <option value="property">Property</option>
                    <option value="credit_card">Credit Card</option>
                    <option value="loan">Loan</option>
                  </select>
                </div>
              </div>

              {newClass === 'gold' ? (
                <div className="space-y-3 rounded-xl border border-[#f59e0b]/30 bg-[#090b0e] p-3">
                  <div>
                    <label htmlFor="acc-ctype" className="block text-xs font-medium text-[#98a4b5]">
                      Metal &amp; Purity (Live Spot Pricing)
                    </label>
                    <select
                      id="acc-ctype"
                      value={newCommodityType}
                      onChange={(e) => setNewCommodityType(e.target.value as CommodityType)}
                      className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#11151b] px-3 py-2 text-sm text-[#f3f5f7]"
                    >
                      {COMMODITY_OPTIONS.map((opt) => (
                        <option key={opt.id} value={opt.id}>
                          {opt.label} —{' '}
                          {formatMoney(
                            getCommodityUnitPrice(opt.id, newCurrency, commodityPrices),
                            newCurrency,
                          )}
                          /g
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="grid grid-cols-3 gap-2">
                    <div>
                      <label htmlFor="acc-grams" className="block text-xs font-medium text-[#98a4b5]">
                        Weight (g)
                      </label>
                      <input
                        id="acc-grams"
                        type="number"
                        inputMode="decimal"
                        step="0.01"
                        min="0.01"
                        required
                        placeholder="50"
                        value={newWeightGrams}
                        onChange={(e) => setNewWeightGrams(e.target.value)}
                        className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#11151b] px-2.5 py-2 text-sm tabular-nums text-[#f3f5f7] outline-none focus:border-[#f59e0b]"
                      />
                    </div>
                    <div>
                      <label htmlFor="acc-curr" className="block text-xs font-medium text-[#98a4b5]">
                        Currency
                      </label>
                      <select
                        id="acc-curr"
                        value={newCurrency}
                        onChange={(e) => setNewCurrency(e.target.value as CurrencyCode)}
                        className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#11151b] px-2.5 py-2 text-sm text-[#f3f5f7]"
                      >
                        <option value="GBP">GBP (£)</option>
                        <option value="INR">INR (₹)</option>
                        <option value="USD">USD ($)</option>
                      </select>
                    </div>
                    <div>
                      <label htmlFor="acc-cost" className="block text-xs font-medium text-[#98a4b5]">
                        Cost (opt)
                      </label>
                      <input
                        id="acc-cost"
                        type="number"
                        inputMode="decimal"
                        step="0.01"
                        min="0"
                        placeholder="0"
                        value={newCostBasis}
                        onChange={(e) => setNewCostBasis(e.target.value)}
                        className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#11151b] px-2.5 py-2 text-sm tabular-nums text-[#f3f5f7] outline-none focus:border-[#f59e0b]"
                      />
                    </div>
                  </div>
                  {Number(newWeightGrams) > 0 && (
                    <div className="flex items-center justify-between rounded-lg bg-[#f59e0b]/10 px-3 py-2 text-xs tabular-nums">
                      <span className="text-[#98a4b5]">Live Spot Value</span>
                      <strong className="text-[#f59e0b]">
                        {formatMoney(
                          Number(newWeightGrams) *
                            getCommodityUnitPrice(newCommodityType, newCurrency, commodityPrices),
                          newCurrency,
                        )}
                      </strong>
                    </div>
                  )}
                </div>
              ) : (
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="acc-curr" className="block text-xs font-medium text-[#98a4b5]">
                      Currency
                    </label>
                    <select
                      id="acc-curr"
                      value={newCurrency}
                      onChange={(e) => setNewCurrency(e.target.value as CurrencyCode)}
                      className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2.5 text-sm text-[#f3f5f7]"
                    >
                      <option value="GBP">GBP (£)</option>
                      <option value="USD">USD ($)</option>
                      <option value="INR">INR (₹)</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="acc-bal" className="block text-xs font-medium text-[#98a4b5]">
                      Current Balance
                    </label>
                    <input
                      id="acc-bal"
                      type="number"
                      inputMode="decimal"
                      step="0.01"
                      placeholder="0.00"
                      value={newBalance}
                      onChange={(e) => setNewBalance(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-sm tabular-nums text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                    />
                  </div>
                </div>
              )}

              {accError && (
                <p
                  role="alert"
                  className="rounded-lg bg-[#f06464]/15 px-3 py-2 text-xs text-[#f06464]"
                >
                  {accError}
                </p>
              )}

              <button
                type="submit"
                disabled={savingAcc}
                className="w-full rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] transition hover:bg-[#1eb37d] disabled:opacity-60"
              >
                {savingAcc ? 'Saving...' : 'Save Account'}
              </button>
            </form>
          </div>
        </div>
      )}

      {/* Account Edit + Ledger Drawer */}
      {selectedAccount && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`${selectedAccount.name} ledger`}
          className="fixed inset-0 z-40 flex items-end justify-center bg-black/70 sm:items-center sm:p-4"
        >
          <div className="max-h-[88dvh] w-full max-w-md overflow-y-auto rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-base font-semibold">{selectedAccount.name}</h2>
                <p className="text-xs text-[#687588]">
                  {selectedAccount.institution} · Native {selectedAccount.currency}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSelectedAccount(null)}
                aria-label="Close account ledger"
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={(e) => void handleSaveAccountEdits(e)} className="mt-4 space-y-3">
              <div className="grid grid-cols-2 gap-2.5">
                <div>
                  <label htmlFor="ed-name" className="block text-[11px] text-[#98a4b5]">
                    Account Name
                  </label>
                  <input
                    id="ed-name"
                    value={editName}
                    onChange={(e) => setEditName(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-2 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                  />
                </div>
                <div>
                  <label htmlFor="ed-inst" className="block text-[11px] text-[#98a4b5]">
                    Institution
                  </label>
                  <input
                    id="ed-inst"
                    value={editInst}
                    onChange={(e) => setEditInst(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-2 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2.5">
                <div>
                  <label htmlFor="ed-class" className="block text-[11px] text-[#98a4b5]">
                    Category
                  </label>
                  <select
                    id="ed-class"
                    value={editClass}
                    onChange={(e) => setEditClass(e.target.value as AccountItem['accountClass'])}
                    className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-2 text-xs text-[#f3f5f7]"
                  >
                    <option value="cash">Cash &amp; Savings</option>
                    <option value="gold">Commodities (Gold / Silver)</option>
                    <option value="pension">Pension</option>
                    <option value="property">Property</option>
                    <option value="credit_card">Credit Card</option>
                    <option value="loan">Loan</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="ed-curr" className="block text-[11px] text-[#98a4b5]">
                    Currency
                  </label>
                  <select
                    id="ed-curr"
                    value={editCurrency}
                    onChange={(e) => setEditCurrency(e.target.value as CurrencyCode)}
                    className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-2 text-xs text-[#f3f5f7]"
                  >
                    <option value="GBP">GBP (£)</option>
                    <option value="USD">USD ($)</option>
                    <option value="INR">INR (₹)</option>
                  </select>
                </div>
              </div>

              {editClass === 'gold' && (
                <div className="grid grid-cols-3 gap-2 rounded-xl border border-[#f59e0b]/25 bg-[#090b0e] p-2.5">
                  <div>
                    <label htmlFor="ed-ctype" className="block text-[10px] text-[#98a4b5]">
                      Purity
                    </label>
                    <select
                      id="ed-ctype"
                      value={editCommodityType}
                      onChange={(e) => setEditCommodityType(e.target.value as CommodityType)}
                      className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs text-[#f3f5f7]"
                    >
                      {COMMODITY_OPTIONS.map((o) => (
                        <option key={o.id} value={o.id}>
                          {o.short}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="ed-grams" className="block text-[10px] text-[#98a4b5]">
                      Weight (g)
                    </label>
                    <input
                      id="ed-grams"
                      type="number"
                      step="0.01"
                      min="0.01"
                      value={editWeightGrams}
                      onChange={(e) => setEditWeightGrams(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs tabular-nums text-[#f3f5f7]"
                    />
                  </div>
                  <div>
                    <label htmlFor="ed-cost" className="block text-[10px] text-[#98a4b5]">
                      Cost ({editCurrency})
                    </label>
                    <input
                      id="ed-cost"
                      type="number"
                      step="0.01"
                      min="0"
                      value={editCostBasis}
                      onChange={(e) => setEditCostBasis(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs tabular-nums text-[#f3f5f7]"
                    />
                  </div>
                </div>
              )}

              <div className="flex gap-2">
                {editClass === 'gold' ? (
                  <div className="flex flex-1 items-center justify-between rounded-xl border border-[#f59e0b]/30 bg-[#090b0e] px-3 py-2 text-sm tabular-nums">
                    <span className="text-xs text-[#98a4b5]">Live Spot</span>
                    <strong className="text-base text-[#f59e0b]">
                      {formatMoney(
                        (Number(editWeightGrams) || 0) *
                          getCommodityUnitPrice(editCommodityType, editCurrency, commodityPrices),
                        editCurrency,
                      )}
                    </strong>
                  </div>
                ) : (
                  <input
                    type="number"
                    inputMode="decimal"
                    step="0.01"
                    aria-label="Update balance"
                    value={editBalance}
                    onChange={(e) => setEditBalance(e.target.value)}
                    className="flex-1 rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-lg font-semibold tabular-nums text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                  />
                )}
                <button
                  type="submit"
                  disabled={savingEdit}
                  className="rounded-xl bg-[#22c58b] px-4 py-2 text-xs font-semibold text-[#06130e] disabled:opacity-60"
                >
                  {savingEdit ? 'Saving...' : 'Save'}
                </button>
                {confirmDelete ? (
                  <button
                    type="button"
                    onClick={() => {
                      void deleteAccount(selectedAccount.id)
                      setSelectedAccount(null)
                    }}
                    className="rounded-xl bg-[#f06464] px-3 py-2 text-xs font-semibold text-white"
                  >
                    Confirm
                  </button>
                ) : (
                  <button
                    type="button"
                    aria-label="Delete account"
                    onClick={() => setConfirmDelete(true)}
                    className="rounded-xl border border-[#f06464]/35 bg-[#f06464]/10 p-2 text-[#f06464] hover:bg-[#f06464]/20"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                )}
              </div>
            </form>

            {/* Manual Ledger Entry + Bank Statement CSV Import (HSBC UK / Generic) */}
            <div className="mt-5 flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#687588]">
                Account Ledger ({selectedTxns.length})
              </h3>
              <div className="flex items-center gap-2.5">
                <label className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1 text-[11px] font-medium text-[#f3f5f7] hover:border-[#2d3848]">
                  {uploadingStmt ? (
                    <Loader2 className="h-3 w-3 animate-spin text-[#22c58b]" />
                  ) : (
                    <Upload className="h-3 w-3 text-[#22c58b]" />
                  )}
                  {uploadingStmt ? 'Importing...' : 'Import CSV'}
                  <input
                    type="file"
                    accept=".csv,text/csv"
                    disabled={uploadingStmt}
                    className="sr-only"
                    onChange={(e) => {
                      void handleImportStatementCsv(e.target.files?.[0])
                      e.target.value = ''
                    }}
                  />
                </label>
                <button
                  type="button"
                  onClick={() => setTxOpen((v) => !v)}
                  className="inline-flex items-center gap-1 text-xs font-medium text-[#22c58b] hover:underline"
                >
                  <Plus className="h-3.5 w-3.5" />
                  {txOpen ? 'Cancel' : 'Log Entry'}
                </button>
              </div>
            </div>

            <label className="mt-2 flex items-center justify-between rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-1.5 text-[11px] text-[#98a4b5]">
              <span>Apply CSV net change to balance (off for historical backfills)</span>
              <input
                type="checkbox"
                checked={applyStmtBalance}
                onChange={(e) => setApplyStmtBalance(e.target.checked)}
                className="h-3.5 w-3.5 accent-[#22c58b]"
              />
            </label>

            {stmtStatus && (
              <p
                role="status"
                className="mt-2 rounded-lg border border-[#22c58b]/30 bg-[#22c58b]/10 px-3 py-2 text-[11px] text-[#f3f5f7]"
              >
                {stmtStatus}
              </p>
            )}

            {selectedTxns.length > 0 && (
              <div className="mt-2.5 grid grid-cols-3 gap-2 text-[11px] tabular-nums">
                <div className="rounded-lg bg-[#090b0e] p-2">
                  <p className="text-[#687588]">Total In</p>
                  <p className="mt-0.5 font-semibold text-[#22c58b]">
                    {formatMoney(ledgerStats.totalIn, selectedAccount.currency, { compact: true })}
                  </p>
                </div>
                <div className="rounded-lg bg-[#090b0e] p-2">
                  <p className="text-[#687588]">Total Out</p>
                  <p className="mt-0.5 font-semibold text-[#f3f5f7]">
                    {formatMoney(ledgerStats.totalOut, selectedAccount.currency, { compact: true })}
                  </p>
                </div>
                <div className="rounded-lg bg-[#090b0e] p-2">
                  <p className="text-[#687588]">Interest</p>
                  <p className="mt-0.5 font-semibold text-[#38bdf8]">
                    {formatMoney(ledgerStats.interest, selectedAccount.currency)}
                  </p>
                </div>
              </div>
            )}

            {txOpen && (
              <form
                onSubmit={(e) => void handleAddLedgerEntry(e)}
                className="mt-2.5 space-y-2.5 rounded-xl border border-[#1f2733] bg-[#090b0e] p-3"
              >
                <div className="grid grid-cols-2 gap-2">
                  <select
                    value={txType}
                    onChange={(e) => setTxType(e.target.value as 'income' | 'expense')}
                    className="rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                  >
                    <option value="income">Deposit / Income (+)</option>
                    <option value="expense">Withdrawal / Debit (-)</option>
                  </select>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    required
                    placeholder={`Amount (${selectedAccount.currency})`}
                    value={txAmount}
                    onChange={(e) => setTxAmount(e.target.value)}
                    className="rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs tabular-nums text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                  />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    placeholder="Description"
                    value={txDesc}
                    onChange={(e) => setTxDesc(e.target.value)}
                    className="rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                  />
                  <input
                    placeholder="Category"
                    value={txCat}
                    onChange={(e) => setTxCat(e.target.value)}
                    className="rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                  />
                </div>
                <button
                  type="submit"
                  disabled={savingTx}
                  className="w-full rounded-lg bg-[#22c58b] py-1.5 text-xs font-semibold text-[#06130e] disabled:opacity-50"
                >
                  {savingTx ? 'Saving...' : 'Add Ledger Entry'}
                </button>
              </form>
            )}

            {loadingTxns ? (
              <p className="mt-3 text-center text-xs text-[#687588]">Loading ledger...</p>
            ) : selectedTxns.length === 0 ? (
              <p className="mt-3 rounded-lg bg-[#090b0e] p-4 text-center text-xs text-[#687588]">
                No ledger entries logged yet for this account.
              </p>
            ) : (
              <ul className="mt-2 divide-y divide-[#1f2733]">
                {selectedTxns.map((tx) => (
                  <li key={tx.id} className="flex items-center justify-between py-2.5 text-sm">
                    <div>
                      <p className="font-medium text-[#f3f5f7]">{tx.description}</p>
                      <p className="text-xs text-[#687588]">
                        {tx.date} · {tx.category}
                      </p>
                    </div>
                    <span
                      className={`font-semibold tabular-nums ${
                        tx.amount >= 0 ? 'text-[#22c58b]' : 'text-[#f3f5f7]'
                      }`}
                    >
                      {formatMoney(tx.amount, selectedAccount.currency, { signed: true })}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
