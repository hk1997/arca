import { useEffect, useState, type FormEvent } from 'react'
import { ArrowRightLeft, ChevronRight, Plus, Trash2, X } from 'lucide-react'
import { OwnerChip } from '../components/OwnerChip'
import { SparklineChart } from '../components/SparklineChart'
import {
  type AccountItem,
  type AccountTransaction,
  type CurrencyCode,
  NET_WORTH_SERIES,
  convertCurrency,
  formatMoney,
} from '../data/mockData'
import { useArca } from '../state/arcaStore'

const CLASS_LABEL: Record<AccountItem['accountClass'], string> = {
  cash: 'Cash & Savings',
  brokerage: 'Investments',
  pension: 'Pension',
  property: 'Property',
  credit_card: 'Credit Cards',
  loan: 'Loans',
}

export function WealthView() {
  const {
    accounts,
    currency,
    scope,
    assetsInCurrency,
    liabilitiesInCurrency,
    netWorthInCurrency,
    openQuickAdd,
    createAccount,
    updateAccountBalance,
    deleteAccount,
    loadAccountTransactions,
  } = useArca()

  const [subTab, setSubTab] = useState<'accounts' | 'history'>('accounts')
  const [selectedAccount, setSelectedAccount] = useState<AccountItem | null>(null)
  const [selectedTxns, setSelectedTxns] = useState<AccountTransaction[]>([])
  const [loadingTxns, setLoadingTxns] = useState(false)
  const [editBalance, setEditBalance] = useState('')

  const [addOpen, setAddOpen] = useState(false)
  const [savingAcc, setSavingAcc] = useState(false)
  const [accError, setAccError] = useState<string | null>(null)
  const [newName, setNewName] = useState('')
  const [newInst, setNewInst] = useState('')
  const [newClassification, setNewClassification] = useState<'asset' | 'liability'>('asset')
  const [newClass, setNewClass] = useState<AccountItem['accountClass']>('cash')
  const [newCurrency, setNewCurrency] = useState<CurrencyCode>('GBP')
  const [newBalance, setNewBalance] = useState('')

  useEffect(() => {
    if (!selectedAccount) return
    setEditBalance(String(selectedAccount.balance))
    setLoadingTxns(true)
    void loadAccountTransactions(selectedAccount.id)
      .then(setSelectedTxns)
      .catch(() => setSelectedTxns([]))
      .finally(() => setLoadingTxns(false))
  }, [selectedAccount, loadAccountTransactions])

  const grouped = accounts.reduce<Record<string, AccountItem[]>>((acc, item) => {
    const key = CLASS_LABEL[item.accountClass] || 'Other'
    acc[key] = acc[key] ? [...acc[key], item] : [item]
    return acc
  }, {})

  const historySeries = NET_WORTH_SERIES['1Y']
  const historyValues = historySeries.valuesGbp.map((v) => convertCurrency(v, 'GBP', currency))

  const handleCreateAccount = async (e: FormEvent) => {
    e.preventDefault()
    if (!newName.trim() || savingAcc) return
    setSavingAcc(true)
    setAccError(null)
    try {
      await createAccount({
        name: newName,
        institution: newInst,
        classification: newClassification,
        accountClass: newClass,
        balance: Number(newBalance) || 0,
        currency: newCurrency,
      })
      setNewName('')
      setNewInst('')
      setNewBalance('')
      setAddOpen(false)
    } catch (err: unknown) {
      setAccError(err instanceof Error ? err.message : 'Failed to save account')
    } finally {
      setSavingAcc(false)
    }
  }

  const handleSaveBalance = async (e: FormEvent) => {
    e.preventDefault()
    if (!selectedAccount) return
    const val = Number(editBalance)
    if (!Number.isFinite(val)) return
    await updateAccountBalance(selectedAccount.id, val)
    setSelectedAccount({ ...selectedAccount, balance: val })
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Wealth &amp; Accounts</h1>
          <p className="text-xs text-[#687588]">Multi-currency ledger with automatic FX conversion</p>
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

      {/* Segmented Switch */}
      <div className="grid grid-cols-2 gap-1 rounded-xl bg-[#11151b] p-1 ring-1 ring-[#1f2733]">
        <button
          type="button"
          onClick={() => setSubTab('accounts')}
          className={`rounded-lg py-2 text-xs font-semibold transition ${
            subTab === 'accounts' ? 'bg-[#171d26] text-[#f3f5f7]' : 'text-[#687588]'
          }`}
        >
          Accounts ({accounts.length})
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
        accounts.length === 0 ? (
          <section className="rounded-xl border border-dashed border-[#2d3848] bg-[#11151b] p-8 text-center">
            <p className="text-sm font-medium text-[#f3f5f7]">No accounts added yet</p>
            <p className="mt-1 text-xs text-[#687588]">
              Add bank accounts, brokerages, property, or cards to start tracking net worth.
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
            {Object.entries(grouped).map(([groupName, items]) => (
              <section key={groupName} className="rounded-xl border border-[#1f2733] bg-[#11151b]">
                <div className="border-b border-[#1f2733] px-4 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#687588]">
                  {groupName}
                </div>
                <ul className="divide-y divide-[#1f2733]">
                  {items.map((acc) => {
                    const converted = convertCurrency(acc.balance, acc.currency, currency)
                    const isLiability = acc.classification === 'liability'
                    return (
                      <li key={acc.id}>
                        <button
                          type="button"
                          onClick={() => setSelectedAccount(acc)}
                          className="flex w-full items-center justify-between px-4 py-3 text-left transition hover:bg-[#171d26]/60"
                        >
                          <div>
                            <div className="flex flex-wrap items-center gap-2">
                              <p className="text-sm font-medium text-[#f3f5f7]">{acc.name}</p>
                              {scope === 'household' && (
                                <OwnerChip name={acc.ownerName} isMe={acc.owner === 'me'} />
                              )}
                            </div>
                            <p className="text-xs text-[#687588]">
                              {acc.institution} · {acc.updatedLabel}
                            </p>
                          </div>
                          <div className="flex items-center gap-2">
                            <div className="text-right tabular-nums">
                              <p
                                className={`text-sm font-semibold ${
                                  isLiability ? 'text-[#f06464]' : 'text-[#f3f5f7]'
                                }`}
                              >
                                {isLiability ? '-' : ''}
                                {formatMoney(converted, currency)}
                              </p>
                              {acc.currency !== currency && (
                                <p className="text-[11px] text-[#687588]">
                                  {formatMoney(acc.balance, acc.currency)}
                                </p>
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
            ))}
          </div>
        )
      ) : (
        <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-5">
          <h2 className="text-sm font-semibold">12-Month Nightly Snapshots</h2>
          <p className="mt-1 text-xs text-[#687588]">
            Captured automatically every night at 23:59 UTC via EventBridge → DynamoDB
          </p>
          <div className="mt-4">
            <SparklineChart
              labels={historySeries.labels}
              series={[{ label: 'Net Worth', values: historyValues, color: '#22c58b', fill: true }]}
              height={160}
              ariaLabel="12-month net worth snapshot history"
            />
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
                  placeholder="e.g. HSBC UK, SBI, Trading 212"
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
                    <option value="brokerage">Investments</option>
                    <option value="pension">Pension</option>
                    <option value="property">Property</option>
                    <option value="credit_card">Credit Card</option>
                    <option value="loan">Loan</option>
                  </select>
                </div>
              </div>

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

              {accError && (
                <p role="alert" className="rounded-lg bg-[#f06464]/15 px-3 py-2 text-xs text-[#f06464]">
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

      {/* Account Ledger & Edit Balance Drawer */}
      {selectedAccount && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`${selectedAccount.name} ledger`}
          className="fixed inset-0 z-40 flex items-end justify-center bg-black/70 sm:items-center sm:p-4"
        >
          <div className="max-h-[85dvh] w-full max-w-md overflow-y-auto rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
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

            <form onSubmit={(e) => void handleSaveBalance(e)} className="mt-4 flex gap-2">
              <input
                type="number"
                inputMode="decimal"
                step="0.01"
                aria-label="Update balance"
                value={editBalance}
                onChange={(e) => setEditBalance(e.target.value)}
                className="flex-1 rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-lg font-semibold tabular-nums text-[#f3f5f7] outline-none focus:border-[#22c58b]"
              />
              <button
                type="submit"
                className="rounded-xl bg-[#22c58b] px-4 py-2 text-xs font-semibold text-[#06130e]"
              >
                Update
              </button>
              <button
                type="button"
                aria-label="Delete account"
                onClick={() => {
                  void deleteAccount(selectedAccount.id)
                  setSelectedAccount(null)
                }}
                className="rounded-xl border border-[#f06464]/35 bg-[#f06464]/10 p-2 text-[#f06464] hover:bg-[#f06464]/20"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </form>

            <h3 className="mt-5 text-xs font-semibold uppercase tracking-wider text-[#687588]">
              Recent Ledger Entries
            </h3>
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
