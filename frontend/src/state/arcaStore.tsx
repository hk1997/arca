import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import {
  type AccountItem,
  type AccountTransaction,
  type AutomationJob,
  type CategoryRule,
  type CurrencyCode,
  type ExpenseItem,
  type FinancialGoal,
  INITIAL_ACCOUNT_TXNS,
  INITIAL_ACCOUNTS,
  INITIAL_AUTOMATIONS,
  INITIAL_EXPENSES,
  INITIAL_GOALS,
  INITIAL_HOLDINGS,
  INITIAL_RULES,
  PORTFOLIOS,
  type PortfolioHolding,
  type PortfolioSummary,
  type TabId,
  type ViewScope,
  convertCurrency,
  setLiveFxRates,
} from '../data/mockData'
import { apiFetch, apiUploadCsv } from '../lib/api'
import {
  type CognitoSession,
  clearSession,
  isCognitoConfigured,
  loadSession,
} from '../lib/cognito'

interface HouseholdMember {
  user_id: string
  email: string
  name: string
}

export interface ToastMessage {
  id: number
  type: 'success' | 'error' | 'info'
  message: string
}

export interface SyncedPortfolioAccount {
  portfolioId: string
  name: string
  broker: string
  owner: 'me' | 'partner'
  ownerName: string
  holdingsCount: number
  valueInCurrency: number
  costInCurrency: number
  pnlInCurrency: number
  pnlPct: number
}

interface ArcaContextValue {
  mode: 'demo' | 'live'
  authenticated: boolean
  userEmail: string
  userName: string
  householdMembers: HouseholdMember[]
  isBusy: boolean
  busyLabel: string | null
  toast: ToastMessage | null
  dismissToast: () => void
  signInSuccess: (session: CognitoSession) => void
  enterDemo: () => void
  logout: () => void
  activeTab: TabId
  setActiveTab: (tab: TabId) => void
  selectedInvestPortfolio: string
  setSelectedInvestPortfolio: (portfolioId: string) => void
  openPortfolioInInvest: (portfolioId: string) => void
  currency: CurrencyCode
  setCurrency: (c: CurrencyCode) => void
  scope: ViewScope
  setScope: (s: ViewScope) => void
  quickAddOpen: boolean
  openQuickAdd: (initialMode?: 'expense' | 'transfer' | 'goal') => void
  closeQuickAdd: () => void
  quickAddMode: 'expense' | 'transfer' | 'goal'
  accounts: AccountItem[]
  syncedEquityPortfolios: SyncedPortfolioAccount[]
  equitiesTotalInCurrency: number
  accountTxns: AccountTransaction[]
  expenses: ExpenseItem[]
  rules: CategoryRule[]
  portfolios: PortfolioSummary[]
  holdings: PortfolioHolding[]
  goals: FinancialGoal[]
  automations: AutomationJob[]
  netWorthInCurrency: number
  assetsInCurrency: number
  liabilitiesInCurrency: number
  addExpense: (input: { merchant: string; category: string; amount: number; isJoint: boolean }) => void
  categorizeExpense: (expenseId: string, category: string, saveRule?: boolean) => void
  uploadExpensesCsv: (file: File) => Promise<string>
  uploadBrokerCsv: (portfolioId: string, file: File) => Promise<string>
  createAccount: (input: {
    name: string
    institution: string
    classification: 'asset' | 'liability'
    accountClass: AccountItem['accountClass']
    balance: number
    currency: CurrencyCode
  }) => Promise<void>
  updateAccountBalance: (accountId: string, balance: number) => Promise<void>
  deleteAccount: (accountId: string) => Promise<void>
  loadAccountTransactions: (accountId: string) => Promise<AccountTransaction[]>
  createPortfolio: (input: { name: string; broker: string }) => Promise<void>
  deletePortfolio: (portfolioId: string) => Promise<void>
  createGoal: (input: {
    title: string
    category: string
    targetAmount: number
    currentAmount: number
    targetDate: string
    linkedLabel: string
  }) => Promise<void>
  addTransfer: (input: { fromId: string; toId: string; amount: number; note: string }) => void
  addGoalContribution: (goalId: string, amount: number) => void
  toggleAutomation: (id: string) => void
  runAutomationNow: (id: string) => void
  createInviteCode: () => Promise<string>
}

const ArcaContext = createContext<ArcaContextValue | null>(null)

export function ArcaProvider({ children }: { children: ReactNode }) {
  const cognitoEnabled = isCognitoConfigured()
  const [session, setSession] = useState<CognitoSession | null>(() => loadSession())
  const [mode, setMode] = useState<'demo' | 'live'>(() => {
    if (cognitoEnabled) return loadSession() ? 'live' : 'demo'
    return 'demo'
  })
  const [authenticated, setAuthenticated] = useState<boolean>(() =>
    cognitoEnabled ? Boolean(loadSession()) : true,
  )

  const [activeTab, setActiveTab] = useState<TabId>('home')
  const [selectedInvestPortfolio, setSelectedInvestPortfolio] = useState<string>('all')
  const [currency, setCurrency] = useState<CurrencyCode>('GBP')
  const [scope, setScope] = useState<ViewScope>('household')
  const [quickAddOpen, setQuickAddOpen] = useState(false)
  const [quickAddMode, setQuickAddMode] = useState<'expense' | 'transfer' | 'goal'>('expense')

  const [accounts, setAccounts] = useState<AccountItem[]>(INITIAL_ACCOUNTS)
  const [userName, setUserName] = useState<string>('Demo User')
  const [householdMembers, setHouseholdMembers] = useState<HouseholdMember[]>([])
  const [busyCount, setBusyCount] = useState(0)
  const [busyLabel, setBusyLabel] = useState<string | null>(null)
  const [toast, setToast] = useState<ToastMessage | null>(null)
  const [accountTxns, setAccountTxns] = useState<AccountTransaction[]>(INITIAL_ACCOUNT_TXNS)

  const showToast = useCallback((type: ToastMessage['type'], message: string) => {
    const id = Date.now()
    setToast({ id, type, message })
    window.setTimeout(() => {
      setToast((curr) => (curr?.id === id ? null : curr))
    }, 3500)
  }, [])

  const dismissToast = useCallback(() => setToast(null), [])

  const trackAction = useCallback(
    async <T,>(label: string, fn: () => Promise<T>, successMessage?: string): Promise<T> => {
      setBusyCount((c) => c + 1)
      setBusyLabel(label)
      try {
        const result = await fn()
        if (successMessage) showToast('success', successMessage)
        return result
      } catch (err: unknown) {
        showToast('error', err instanceof Error ? err.message : `${label} failed`)
        throw err
      } finally {
        setBusyCount((c) => {
          const next = Math.max(0, c - 1)
          if (next === 0) setBusyLabel(null)
          return next
        })
      }
    },
    [showToast],
  )
  const [expenses, setExpenses] = useState<ExpenseItem[]>(INITIAL_EXPENSES)
  const [rules, setRules] = useState<CategoryRule[]>(INITIAL_RULES)
  const [portfolios, setPortfolios] = useState<PortfolioSummary[]>(PORTFOLIOS)
  const [holdings, setHoldings] = useState<PortfolioHolding[]>(INITIAL_HOLDINGS)
  const [goals, setGoals] = useState<FinancialGoal[]>(INITIAL_GOALS)
  const [automations, setAutomations] = useState<AutomationJob[]>(INITIAL_AUTOMATIONS)

  const syncFromApi = useCallback(async () => {
    setBusyCount((c) => c + 1)
    setBusyLabel('Syncing live data...')
    try {
      const [me, fxResp, accs, exps, rls, unified, gls, autos] = await Promise.all([
        apiFetch<{ user_id: string; name?: string; email?: string; members?: HouseholdMember[] }>(
          '/api/v1/me',
        ),
        apiFetch<{ rates?: Partial<Record<CurrencyCode, number>> }>('/api/v1/fx').catch(() => ({
          rates: undefined,
        })),
        apiFetch<Array<Record<string, unknown>>>('/api/v1/accounts'),
        apiFetch<Array<Record<string, unknown>>>('/api/v1/expenses'),
        apiFetch<Array<Record<string, unknown>>>('/api/v1/category-rules'),
        apiFetch<{
          portfolios?: Array<Record<string, unknown>>
          holdings?: Array<Record<string, unknown>>
        }>(`/api/v1/portfolios/unified?currency=${currency}`),
        apiFetch<Array<Record<string, unknown>>>('/api/v1/goals'),
        apiFetch<Array<Record<string, unknown>>>('/api/v1/automations'),
      ])

      if (fxResp.rates) setLiveFxRates(fxResp.rates)

      const myId = me.user_id
      if (me.name) setUserName(me.name)
      const memberList = Array.isArray(me.members) ? me.members : []
      if (memberList.length > 0) setHouseholdMembers(memberList)

      const firstNameById = new Map<string, string>()
      for (const m of memberList) {
        const first = (m.name || m.email || '').trim().split(/\s+/)[0]
        if (first) firstNameById.set(m.user_id, first)
      }
      const resolveOwnerName = (ownerId: unknown) => {
        const oid = String(ownerId || myId)
        return firstNameById.get(oid) || (oid === myId ? 'You' : 'Partner')
      }

      setAccounts(
        accs.map((a) => ({
          id: String(a.id),
          name: String(a.name),
          institution: String(a.institution || ''),
          classification: a.classification === 'liability' ? 'liability' : 'asset',
          accountClass: (a.account_class as AccountItem['accountClass']) || 'cash',
          balance: Number(a.balance || 0),
          currency: (a.currency as CurrencyCode) || 'GBP',
          owner: String(a.owner_id || myId) === myId ? 'me' : 'partner',
          ownerName: resolveOwnerName(a.owner_id),
          updatedLabel: 'Synced',
        })),
      )

      setExpenses(
        exps.map((e) => ({
          id: String(e.id),
          date: String(e.date),
          month: String(e.month),
          merchant: String(e.merchant),
          category: String(e.category),
          amountGbp: Number(e.amount_gbp || e.amount || 0),
          isJoint: Boolean(e.is_joint),
          owner: String(e.owner_id || myId) === myId ? 'me' : 'partner',
          ownerName: resolveOwnerName(e.owner_id),
          uncategorized: Boolean(e.uncategorized),
        })),
      )

      setRules(
        rls.map((r) => ({
          id: String(r.id),
          pattern: String(r.pattern),
          category: String(r.category),
          matches: 0,
        })),
      )

      if (unified.portfolios) {
        setPortfolios(
          unified.portfolios.map((p) => ({
            id: String(p.id),
            name: String(p.name),
            broker: String(p.broker || 'Broker'),
            owner: String(p.owner_id || myId) === myId ? 'me' : 'partner',
            ownerName: resolveOwnerName(p.owner_id),
            realizedPnlGbp: Number(p.realized_pnl_gbp || 0),
            dividendsYtdGbp: Number(p.dividends_ytd_gbp || 0),
          })),
        )
      }

      if (unified.holdings) {
        setHoldings(
          unified.holdings.map((h) => ({
            id: String(h.id),
            portfolioId: String(h.portfolio_id),
            ticker: String(h.ticker),
            name: String(h.name || h.ticker),
            market: (h.market as PortfolioHolding['market']) || 'US',
            shares: Number(h.shares || 0),
            avgCost: Number(h.avg_cost || 0),
            price: Number(h.price || h.avg_cost || 0),
            currency: (h.currency as CurrencyCode) || 'USD',
            dayChangePct: Number(h.day_change_pct || 0),
            sector: String(h.sector || 'Equity'),
          })),
        )
      }

      setGoals(
        gls.map((g) => ({
          id: String(g.id),
          title: String(g.title),
          category: String(g.category || 'Savings'),
          targetGbp: Number(g.target_gbp || 0),
          currentGbp: Number(g.current_gbp || 0),
          targetDate: String(g.target_date || '2028-01-01'),
          linkedLabel: String(g.linked_label || 'Manual'),
          isShared: Boolean(g.is_shared),
          monthlyContributionGbp: Number(g.monthly_contribution_gbp || 0),
        })),
      )

      setAutomations(
        autos.map((j) => ({
          id: String(j.id),
          name: String(j.name),
          schedule: String(j.schedule),
          description: String(j.description),
          enabled: Boolean(j.enabled),
          lastRun: String(j.last_run || 'Ready'),
          status: j.enabled ? 'healthy' : 'paused',
        })),
      )
    } catch {
      // Fall back quietly if backend is offline during local UI work
    } finally {
      setBusyCount((c) => {
        const next = Math.max(0, c - 1)
        if (next === 0) setBusyLabel(null)
        return next
      })
    }
  }, [currency])

  useEffect(() => {
    if (mode === 'live' && authenticated) {
      void syncFromApi()
    }
  }, [mode, authenticated, syncFromApi])

  const signInSuccess = (newSession: CognitoSession) => {
    setSession(newSession)
    setMode('live')
    setAuthenticated(true)
  }

  const enterDemo = () => {
    setMode('demo')
    setAuthenticated(true)
  }

  const logout = () => {
    clearSession()
    setSession(null)
    if (cognitoEnabled) {
      setAuthenticated(false)
    } else {
      setMode('demo')
    }
  }

  const openPortfolioInInvest = useCallback((portfolioId: string) => {
    setSelectedInvestPortfolio(portfolioId)
    setActiveTab('invest')
  }, [])

  // Exclude legacy manual brokerage rows so Equity Portfolios are always the single live source of truth
  const scopedAccounts = useMemo(
    () =>
      accounts.filter((a) => {
        if (a.accountClass === 'brokerage') return false
        return scope === 'household' || a.owner === 'me'
      }),
    [accounts, scope],
  )

  const syncedEquityPortfolios = useMemo<SyncedPortfolioAccount[]>(() => {
    const visiblePorts =
      scope === 'household' ? portfolios : portfolios.filter((p) => p.owner === 'me')
    const byPort = new Map<string, { value: number; cost: number; count: number }>()
    for (const h of holdings) {
      const val = convertCurrency(h.shares * h.price, h.currency, currency)
      const cost = convertCurrency(h.shares * h.avgCost, h.currency, currency)
      const prev = byPort.get(h.portfolioId) ?? { value: 0, cost: 0, count: 0 }
      prev.value += val
      prev.cost += cost
      prev.count += 1
      byPort.set(h.portfolioId, prev)
    }
    return visiblePorts
      .map((p): SyncedPortfolioAccount => {
        const agg = byPort.get(p.id) ?? { value: 0, cost: 0, count: 0 }
        const pnl = agg.value - agg.cost
        const pnlPct = agg.cost > 0 ? (pnl / agg.cost) * 100 : 0
        return {
          portfolioId: p.id,
          name: p.name,
          broker: p.broker,
          owner: p.owner,
          ownerName: p.ownerName || (p.owner === 'me' ? 'You' : 'Partner'),
          holdingsCount: agg.count,
          valueInCurrency: agg.value,
          costInCurrency: agg.cost,
          pnlInCurrency: pnl,
          pnlPct,
        }
      })
      .filter((p) => p.holdingsCount > 0 || p.valueInCurrency > 0)
      .sort((a, b) => b.valueInCurrency - a.valueInCurrency)
  }, [portfolios, holdings, scope, currency])

  const equitiesTotalInCurrency = useMemo(
    () => syncedEquityPortfolios.reduce((sum, p) => sum + p.valueInCurrency, 0),
    [syncedEquityPortfolios],
  )

  const { assetsInCurrency, liabilitiesInCurrency, netWorthInCurrency } = useMemo(() => {
    let assets = equitiesTotalInCurrency
    let liabilities = 0
    for (const acc of scopedAccounts) {
      const val = convertCurrency(acc.balance, acc.currency, currency)
      if (acc.classification === 'asset') assets += val
      else liabilities += val
    }
    return {
      assetsInCurrency: assets,
      liabilitiesInCurrency: liabilities,
      netWorthInCurrency: assets - liabilities,
    }
  }, [scopedAccounts, equitiesTotalInCurrency, currency])

  const openQuickAdd = (initialMode: 'expense' | 'transfer' | 'goal' = 'expense') => {
    setQuickAddMode(initialMode)
    setQuickAddOpen(true)
  }

  const closeQuickAdd = () => setQuickAddOpen(false)

  const addExpense: ArcaContextValue['addExpense'] = ({ merchant, category, amount, isJoint }) => {
    const amountGbp = convertCurrency(amount, currency, 'GBP')
    const newItem: ExpenseItem = {
      id: `exp-${Date.now()}`,
      date: new Date().toISOString().slice(0, 10),
      month: new Date().toISOString().slice(0, 7),
      merchant: merchant.trim() || category,
      category,
      amountGbp,
      isJoint,
      owner: 'me',
      ownerName: userName.split(/\s+/)[0] || 'You',
    }
    setExpenses((prev) => [newItem, ...prev])
    if (mode === 'live') {
      void trackAction(
        'Saving expense...',
        async () => {
          await apiFetch('/api/v1/expenses', {
            method: 'POST',
            body: JSON.stringify({
              merchant: newItem.merchant,
              category,
              amount,
              currency,
              is_joint: isJoint,
            }),
          })
          await syncFromApi()
        },
        'Expense saved',
      )
    } else {
      showToast('success', 'Expense saved (demo)')
    }
  }

  const categorizeExpense: ArcaContextValue['categorizeExpense'] = (
    expenseId,
    category,
    saveRule = false,
  ) => {
    const target = expenses.find((e) => e.id === expenseId)
    setExpenses((prev) =>
      prev.map((e) => (e.id === expenseId ? { ...e, category, uncategorized: false } : e)),
    )
    if (saveRule && target) {
      const token = target.merchant.split(/\s+/)[0].toUpperCase().replace(/[^A-Z0-9]/g, '')
      if (token) {
        setRules((prev) => [
          { id: `r-${Date.now()}`, pattern: token, category, matches: 1 },
          ...prev,
        ])
      }
    }
    if (mode === 'live') {
      void trackAction(
        'Categorizing...',
        async () => {
          await apiFetch(`/api/v1/expenses/${expenseId}`, {
            method: 'PATCH',
            body: JSON.stringify({ category, save_rule: saveRule }),
          })
        },
        `Categorized as ${category}`,
      )
    } else {
      showToast('success', `Categorized as ${category}`)
    }
  }

  const uploadExpensesCsv = async (file: File): Promise<string> => {
    if (mode === 'live') {
      return trackAction('Importing bank CSV...', async () => {
        const res = await apiUploadCsv<{ imported: number; uncategorized: number }>(
          '/api/v1/expenses/upload',
          file,
        )
        await syncFromApi()
        const msg = `Imported ${res.imported} expenses (${res.uncategorized} need triage).`
        showToast('success', msg)
        return msg
      })
    }
    const msg = `Demo mode: "${file.name}" parsed locally. Sign in on AWS to persist to DynamoDB.`
    showToast('info', msg)
    return msg
  }

  const uploadBrokerCsv = async (portfolioId: string, file: File): Promise<string> => {
    if (mode === 'live') {
      return trackAction('Merging broker CSV...', async () => {
        let targetId = portfolioId
        if (targetId === 'all') {
          if (portfolios[0]) {
            targetId = portfolios[0].id
          } else {
            const created = await apiFetch<{ id: string }>('/api/v1/portfolios', {
              method: 'POST',
              body: JSON.stringify({ name: 'Main Portfolio', broker: 'CSV Import' }),
            })
            targetId = created.id
          }
        }
        const res = await apiUploadCsv<{ imported_transactions: number; holdings_count: number }>(
          `/api/v1/portfolios/${targetId}/import/csv`,
          file,
        )
        await syncFromApi()
        const msg = `Merged ${res.imported_transactions} trades → ${res.holdings_count} active holdings.`
        showToast('success', msg)
        return msg
      })
    }
    const msg = `Demo mode: "${file.name}" ready for Trading 212 / Schwab import when signed in.`
    showToast('info', msg)
    return msg
  }

  const createAccount: ArcaContextValue['createAccount'] = async (input) => {
    const tempId = `acc-${Date.now()}`
    const optimistic: AccountItem = {
      id: tempId,
      name: input.name.trim(),
      institution: input.institution.trim() || input.name.trim(),
      classification: input.classification,
      accountClass: input.accountClass,
      balance: input.balance,
      currency: input.currency,
      owner: 'me',
      ownerName: userName.split(/\s+/)[0] || 'You',
      updatedLabel: 'Just now',
    }
    if (mode === 'live') {
      await trackAction(
        'Creating account...',
        async () => {
          const saved = await apiFetch<Record<string, unknown>>('/api/v1/accounts', {
            method: 'POST',
            body: JSON.stringify({
              name: input.name.trim(),
              institution: input.institution.trim(),
              classification: input.classification,
              account_class: input.accountClass,
              balance: input.balance,
              currency: input.currency,
            }),
          })
          setAccounts((prev) => [
            {
              ...optimistic,
              id: String(saved.id || tempId),
              updatedLabel: 'Synced',
            },
            ...prev,
          ])
        },
        `Added ${optimistic.name}`,
      )
    } else {
      setAccounts((prev) => [optimistic, ...prev])
      showToast('success', `Added ${optimistic.name}`)
    }
  }

  const updateAccountBalance: ArcaContextValue['updateAccountBalance'] = async (
    accountId,
    balance,
  ) => {
    setAccounts((prev) =>
      prev.map((a) => (a.id === accountId ? { ...a, balance, updatedLabel: 'Just now' } : a)),
    )
    if (mode === 'live') {
      await trackAction(
        'Updating balance...',
        async () => {
          await apiFetch(`/api/v1/accounts/${accountId}`, {
            method: 'PATCH',
            body: JSON.stringify({ balance }),
          })
        },
        'Balance updated',
      )
    } else {
      showToast('success', 'Balance updated')
    }
  }

  const deleteAccount: ArcaContextValue['deleteAccount'] = async (accountId) => {
    setAccounts((prev) => prev.filter((a) => a.id !== accountId))
    if (mode === 'live') {
      await trackAction(
        'Deleting account...',
        async () => {
          await apiFetch(`/api/v1/accounts/${accountId}`, { method: 'DELETE' })
        },
        'Account deleted',
      )
    } else {
      showToast('info', 'Account deleted')
    }
  }

  const loadAccountTransactions: ArcaContextValue['loadAccountTransactions'] = async (
    accountId,
  ) => {
    if (mode === 'live') {
      const rows = await apiFetch<Array<Record<string, unknown>>>(
        `/api/v1/accounts/${accountId}/transactions`,
      )
      return rows.map((t) => ({
        id: String(t.id),
        accountId: String(t.account_id || accountId),
        date: String(t.date || ''),
        description: String(t.description || t.category || 'Entry'),
        category: String(t.category || 'General'),
        amount: Number(t.amount || 0),
        type: (t.transaction_type as AccountTransaction['type']) || 'expense',
      }))
    }
    return accountTxns.filter((t) => t.accountId === accountId)
  }

  const createPortfolio: ArcaContextValue['createPortfolio'] = async (input) => {
    const tempId = `port-${Date.now()}`
    const optimistic: PortfolioSummary = {
      id: tempId,
      name: input.name.trim(),
      broker: input.broker.trim() || 'Manual',
      owner: 'me',
      ownerName: userName.split(/\s+/)[0] || 'You',
      realizedPnlGbp: 0,
      dividendsYtdGbp: 0,
    }
    if (mode === 'live') {
      await trackAction(
        'Creating portfolio...',
        async () => {
          const saved = await apiFetch<Record<string, unknown>>('/api/v1/portfolios', {
            method: 'POST',
            body: JSON.stringify({
              name: input.name.trim(),
              broker: input.broker.trim() || 'Manual',
            }),
          })
          setPortfolios((prev) => [
            {
              ...optimistic,
              id: String(saved.id || tempId),
            },
            ...prev,
          ])
        },
        `Created ${optimistic.name}`,
      )
    } else {
      setPortfolios((prev) => [optimistic, ...prev])
      showToast('success', `Created ${optimistic.name}`)
    }
  }

  const deletePortfolio: ArcaContextValue['deletePortfolio'] = async (portfolioId) => {
    setPortfolios((prev) => prev.filter((p) => p.id !== portfolioId))
    setHoldings((prev) => prev.filter((h) => h.portfolioId !== portfolioId))
    if (mode === 'live') {
      await trackAction(
        'Deleting portfolio...',
        async () => {
          await apiFetch(`/api/v1/portfolios/${portfolioId}`, { method: 'DELETE' })
        },
        'Portfolio deleted',
      )
    } else {
      showToast('info', 'Portfolio deleted')
    }
  }

  const createGoal: ArcaContextValue['createGoal'] = async (input) => {
    const tempId = `goal-${Date.now()}`
    const targetGbp = convertCurrency(input.targetAmount, currency, 'GBP')
    const currentGbp = convertCurrency(input.currentAmount, currency, 'GBP')
    const optimistic: FinancialGoal = {
      id: tempId,
      title: input.title.trim(),
      category: input.category,
      targetGbp,
      currentGbp,
      targetDate: input.targetDate,
      linkedLabel: input.linkedLabel.trim() || 'Manual',
      isShared: true,
      monthlyContributionGbp: 0,
    }
    if (mode === 'live') {
      await trackAction(
        'Creating goal...',
        async () => {
          const saved = await apiFetch<Record<string, unknown>>('/api/v1/goals', {
            method: 'POST',
            body: JSON.stringify({
              title: input.title.trim(),
              category: input.category,
              target_amount: input.targetAmount,
              current_amount: input.currentAmount,
              currency,
              target_date: input.targetDate,
              linked_label: input.linkedLabel.trim() || 'Manual',
              is_shared: true,
            }),
          })
          setGoals((prev) => [{ ...optimistic, id: String(saved.id || tempId) }, ...prev])
        },
        `Created goal "${optimistic.title}"`,
      )
    } else {
      setGoals((prev) => [optimistic, ...prev])
      showToast('success', `Created goal "${optimistic.title}"`)
    }
  }

  const addTransfer: ArcaContextValue['addTransfer'] = ({ fromId, toId, amount, note }) => {
    if (fromId === toId || amount <= 0) return
    const fromAcc = accounts.find((a) => a.id === fromId)
    const toAcc = accounts.find((a) => a.id === toId)
    if (!fromAcc || !toAcc) return

    const debitFrom = convertCurrency(amount, currency, fromAcc.currency)
    const creditTo = convertCurrency(amount, currency, toAcc.currency)

    setAccounts((prev) =>
      prev.map((a) => {
        if (a.id === fromId) return { ...a, balance: Math.max(0, a.balance - debitFrom), updatedLabel: 'Just now' }
        if (a.id === toId) {
          const delta = a.classification === 'liability' ? -creditTo : creditTo
          return { ...a, balance: Math.max(0, a.balance + delta), updatedLabel: 'Just now' }
        }
        return a
      }),
    )

    const nowId = Date.now()
    const today = new Date().toISOString().slice(0, 10)
    setAccountTxns((prev) => [
      {
        id: `at-in-${nowId}`,
        accountId: toId,
        date: today,
        description: note || `Transfer from ${fromAcc.name}`,
        category: 'Transfer',
        amount: creditTo,
        type: 'transfer_in',
      },
      {
        id: `at-out-${nowId}`,
        accountId: fromId,
        date: today,
        description: note || `Transfer to ${toAcc.name}`,
        category: 'Transfer',
        amount: -debitFrom,
        type: 'transfer_out',
      },
      ...prev,
    ])

    if (mode === 'live') {
      void trackAction(
        'Logging transfer...',
        async () => {
          await apiFetch('/api/v1/accounts/transfer', {
            method: 'POST',
            body: JSON.stringify({
              from_account_id: fromId,
              to_account_id: toId,
              amount,
              currency,
              note,
            }),
          })
        },
        'Transfer logged',
      )
    } else {
      showToast('success', 'Transfer logged')
    }
  }

  const addGoalContribution: ArcaContextValue['addGoalContribution'] = (goalId, amount) => {
    const amountGbp = convertCurrency(amount, currency, 'GBP')
    setGoals((prev) =>
      prev.map((g) => (g.id === goalId ? { ...g, currentGbp: g.currentGbp + amountGbp } : g)),
    )
    if (mode === 'live') {
      void trackAction(
        'Adding contribution...',
        async () => {
          await apiFetch(`/api/v1/goals/${goalId}/contributions`, {
            method: 'POST',
            body: JSON.stringify({ amount, currency }),
          })
        },
        'Contribution added',
      )
    } else {
      showToast('success', 'Contribution added')
    }
  }

  const toggleAutomation = (id: string) => {
    const current = automations.find((j) => j.id === id)
    const nextEnabled = current ? !current.enabled : true
    setAutomations((prev) =>
      prev.map((job) =>
        job.id === id
          ? { ...job, enabled: nextEnabled, status: nextEnabled ? 'healthy' : 'paused' }
          : job,
      ),
    )
    if (mode === 'live') {
      void trackAction(
        'Updating automation...',
        async () => {
          await apiFetch(`/api/v1/automations/${id}`, {
            method: 'PATCH',
            body: JSON.stringify({ enabled: nextEnabled }),
          })
        },
        nextEnabled ? 'Automation enabled' : 'Automation paused',
      )
    }
  }

  const runAutomationNow = (id: string) => {
    setAutomations((prev) =>
      prev.map((job) =>
        job.id === id ? { ...job, enabled: true, status: 'healthy', lastRun: 'Just now' } : job,
      ),
    )
    if (mode === 'live') {
      void trackAction(
        'Running automation...',
        async () => {
          await apiFetch(`/api/v1/automations/${id}/run`, { method: 'POST' })
        },
        'Automation completed',
      )
    } else {
      showToast('success', 'Automation ran (demo)')
    }
  }

  const createInviteCode = async (): Promise<string> => {
    if (mode === 'live') {
      return trackAction(
        'Generating invite code...',
        async () => {
          const res = await apiFetch<{ invite_code: string }>('/api/v1/household/invite', {
            method: 'POST',
          })
          return res.invite_code
        },
        'Partner invite code ready',
      )
    }
    return 'ARCA-DEMO'
  }

  return (
    <ArcaContext.Provider
      value={{
        mode,
        authenticated,
        userEmail: session?.email || 'demo@arca.app',
        userName: mode === 'live' ? userName : 'Demo User',
        householdMembers,
        isBusy: busyCount > 0,
        busyLabel,
        toast,
        dismissToast,
        signInSuccess,
        enterDemo,
        logout,
        activeTab,
        setActiveTab,
        selectedInvestPortfolio,
        setSelectedInvestPortfolio,
        openPortfolioInInvest,
        currency,
        setCurrency,
        scope,
        setScope,
        quickAddOpen,
        openQuickAdd,
        closeQuickAdd,
        quickAddMode,
        accounts: scopedAccounts,
        syncedEquityPortfolios,
        equitiesTotalInCurrency,
        accountTxns,
        expenses: scope === 'household' ? expenses : expenses.filter((e) => e.owner === 'me'),
        rules,
        portfolios,
        holdings,
        goals,
        automations,
        netWorthInCurrency,
        assetsInCurrency,
        liabilitiesInCurrency,
        addExpense,
        categorizeExpense,
        uploadExpensesCsv,
        uploadBrokerCsv,
        createAccount,
        updateAccountBalance,
        deleteAccount,
        loadAccountTransactions,
        createPortfolio,
        deletePortfolio,
        createGoal,
        addTransfer,
        addGoalContribution,
        toggleAutomation,
        runAutomationNow,
        createInviteCode,
      }}
    >
      {children}
    </ArcaContext.Provider>
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export function useArca(): ArcaContextValue {
  const ctx = useContext(ArcaContext)
  if (!ctx) throw new Error('useArca must be used inside ArcaProvider')
  return ctx
}
