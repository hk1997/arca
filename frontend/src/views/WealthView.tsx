import { useState } from 'react'
import { ArrowRightLeft, ChevronRight, X } from 'lucide-react'
import { OwnerChip } from '../components/OwnerChip'
import { SparklineChart } from '../components/SparklineChart'
import {
  type AccountItem,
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
    accountTxns,
    currency,
    scope,
    assetsInCurrency,
    liabilitiesInCurrency,
    netWorthInCurrency,
    openQuickAdd,
  } = useArca()

  const [subTab, setSubTab] = useState<'accounts' | 'history'>('accounts')
  const [selectedAccount, setSelectedAccount] = useState<AccountItem | null>(null)

  const grouped = accounts.reduce<Record<string, AccountItem[]>>((acc, item) => {
    const key = CLASS_LABEL[item.accountClass]
    acc[key] = acc[key] ? [...acc[key], item] : [item]
    return acc
  }, {})

  const historySeries = NET_WORTH_SERIES['1Y']
  const historyValues = historySeries.valuesGbp.map((v) => convertCurrency(v, 'GBP', currency))
  const selectedTxns = selectedAccount
    ? accountTxns.filter((t) => t.accountId === selectedAccount.id)
    : []

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Wealth &amp; Accounts</h1>
          <p className="text-xs text-[#687588]">Multi-currency ledger with automatic FX conversion</p>
        </div>
        <button
          type="button"
          onClick={() => openQuickAdd('transfer')}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#1f2733] bg-[#11151b] px-3 py-1.5 text-xs font-medium text-[#f3f5f7] hover:border-[#2d3848]"
        >
          <ArrowRightLeft className="h-3.5 w-3.5 text-[#22c58b]" />
          Transfer
        </button>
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
              Your account is fresh! Add bank accounts, brokerages, or cards to start tracking
              multi-currency net worth.
            </p>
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

      {/* Account Ledger Drawer */}
      {selectedAccount && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`${selectedAccount.name} ledger`}
          className="fixed inset-0 z-40 flex items-end justify-center bg-black/70 sm:items-center sm:p-4"
        >
          <div className="w-full max-w-md rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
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

            <p className="mt-3 text-2xl font-semibold tabular-nums">
              {formatMoney(selectedAccount.balance, selectedAccount.currency)}
            </p>

            <h3 className="mt-5 text-xs font-semibold uppercase tracking-wider text-[#687588]">
              Recent Ledger Entries
            </h3>
            {selectedTxns.length === 0 ? (
              <p className="mt-3 rounded-lg bg-[#090b0e] p-4 text-center text-xs text-[#687588]">
                No manual ledger entries logged yet for this account.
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
