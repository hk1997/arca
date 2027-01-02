import { useEffect, useState, type ReactNode } from 'react'
import {
  AlertCircle,
  Brain,
  CheckCircle2,
  FileText,
  Grid2x2,
  Home,
  Landmark,
  Layers,
  Loader2,
  LogOut,
  Plus,
  ReceiptText,
  RefreshCw,
  Search,
  TrendingUp,
  User,
  Users,
  X,
} from 'lucide-react'
import { CURRENCY_SYMBOL, type CurrencyCode, type TabId } from '../data/mockData'
import { useArca } from '../state/arcaStore'
import { FactFinderPalette } from './FactFinderPalette'

const NAV_ITEMS: { id: TabId; label: string; mobileLabel?: string; icon: typeof Home }[] = [
  { id: 'home', label: 'Home', icon: Home },
  { id: 'wealth', label: 'Wealth', icon: Landmark },
  { id: 'spend', label: 'Spend', icon: ReceiptText },
  { id: 'invest', label: 'Invest', icon: TrendingUp },
  { id: 'brain', label: 'Brain', icon: Brain },
  { id: 'documents', label: 'Documents', mobileLabel: 'Docs', icon: FileText },
  { id: 'hub', label: 'Hub', icon: Grid2x2 },
]

const MOBILE_NAV_ITEMS = NAV_ITEMS.filter((item) => item.id !== 'hub')

const CURRENCIES: CurrencyCode[] = ['GBP', 'USD', 'INR']

function getInitials(name: string, email: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  if (parts.length >= 2) return `${parts[0][0]}${parts[1][0]}`.toUpperCase()
  if (parts.length === 1 && parts[0].length >= 2) return parts[0].slice(0, 2).toUpperCase()
  return email.slice(0, 2).toUpperCase()
}

export function AppShell({ children }: { children: ReactNode }) {
  const {
    mode,
    userEmail,
    userName,
    householdMembers,
    isBusy,
    busyLabel,
    toast,
    dismissToast,
    logout,
    refreshData,
    activeTab,
    setActiveTab,
    currency,
    setCurrency,
    scope,
    setScope,
    openQuickAdd,
  } = useArca()

  const [profileOpen, setProfileOpen] = useState(false)
  const [factFinderOpen, setFactFinderOpen] = useState(false)
  const initials = getInitials(userName, userEmail)
  const containerMaxWidth = activeTab === 'documents' ? 'max-w-6xl' : 'max-w-4xl'

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setFactFinderOpen((prev) => !prev)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  const cycleCurrency = () => {
    const idx = CURRENCIES.indexOf(currency)
    setCurrency(CURRENCIES[(idx + 1) % CURRENCIES.length])
  }

  return (
    <div className="min-h-dvh bg-[#090b0e] text-[#f3f5f7] md:flex">
      {/* Desktop Sidebar */}
      <aside className="hidden md:flex md:w-60 md:flex-col md:border-r md:border-[#1f2733] md:bg-[#0d1015] md:px-4 md:py-5">
        <div className="flex items-center gap-2.5 px-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#22c58b]/15 text-[#22c58b] ring-1 ring-[#22c58b]/30">
            <Layers className="h-4 w-4" />
          </div>
          <div>
            <p className="text-sm font-semibold tracking-tight">Arca</p>
            <p className="text-[11px] text-[#687588]">Daily Automations OS</p>
          </div>
        </div>

        <button
          type="button"
          onClick={() => openQuickAdd(activeTab === 'brain' ? 'todo' : 'expense')}
          className="mt-5 flex w-full items-center justify-center gap-2 rounded-lg bg-[#22c58b] px-3 py-2 text-sm font-semibold text-[#06130e] transition hover:bg-[#1eb37d]"
        >
          <Plus className="h-4 w-4" />
          Quick Add
        </button>

        <nav aria-label="Primary navigation" className="mt-5 flex flex-col gap-1">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => {
            const active = activeTab === id
            return (
              <button
                key={id}
                type="button"
                onClick={() => setActiveTab(id)}
                aria-current={active ? 'page' : undefined}
                className={`flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition ${
                  active
                    ? 'bg-[#171d26] text-[#f3f5f7] ring-1 ring-[#2d3848]'
                    : 'text-[#98a4b5] hover:bg-[#11151b] hover:text-[#f3f5f7]'
                }`}
              >
                <Icon className={`h-4 w-4 ${active ? 'text-[#22c58b]' : 'text-[#687588]'}`} />
                {label}
              </button>
            )
          })}
        </nav>

        {/* Desktop Profile Footer */}
        <div className="mt-auto space-y-2 border-t border-[#1f2733] pt-4">
          <button
            type="button"
            onClick={() => setProfileOpen(true)}
            className="flex w-full items-center gap-2.5 rounded-xl border border-[#1f2733] bg-[#11151b] p-2.5 text-left transition hover:border-[#2d3848]"
          >
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#22c58b]/15 text-xs font-semibold text-[#22c58b] ring-1 ring-[#22c58b]/35">
              {initials}
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-semibold text-[#f3f5f7]">{userName}</p>
              <p className="truncate text-[11px] text-[#687588]">{userEmail}</p>
            </div>
          </button>
          <button
            type="button"
            onClick={logout}
            className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-[#1f2733] py-1.5 text-xs font-medium text-[#98a4b5] transition hover:border-[#f06464]/40 hover:text-[#f06464]"
          >
            <LogOut className="h-3.5 w-3.5" />
            Sign Out
          </button>
        </div>
      </aside>

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Sticky Top Header */}
        <header className="sticky top-0 z-20 border-b border-[#1f2733] bg-[#090b0e]/92 backdrop-blur">
          <div className={`mx-auto flex h-14 ${containerMaxWidth} items-center justify-between px-4`}>
            <div className="flex items-center gap-2 md:hidden">
              <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-[#22c58b]/15 text-[#22c58b] ring-1 ring-[#22c58b]/30">
                <Layers className="h-4 w-4" />
              </div>
              <span className="text-base font-semibold tracking-tight">Arca</span>
            </div>

            <div className="hidden items-center gap-3 md:flex">
              <span className="text-sm font-medium capitalize text-[#98a4b5]">
                {NAV_ITEMS.find((i) => i.id === activeTab)?.label}
              </span>
              <button
                type="button"
                onClick={() => setFactFinderOpen(true)}
                aria-label="Open Fact Finder"
                className="inline-flex items-center gap-2 rounded-full border border-[#1f2733] bg-[#11151b] px-3 py-1 text-xs text-[#687588] transition hover:border-[#2d3848] hover:text-[#f3f5f7]"
              >
                <Search className="h-3 w-3 text-[#22c58b]" />
                <span>Find facts…</span>
                <kbd className="rounded bg-[#171d26] px-1.5 py-0.5 text-[10px] font-medium text-[#98a4b5]">
                  ⌘K
                </kbd>
              </button>
            </div>

            <div className="flex items-center gap-2">
              <div
                role="group"
                aria-label="View scope"
                className="inline-flex items-center rounded-full border border-[#1f2733] bg-[#11151b] p-0.5 text-xs font-medium"
              >
                <button
                  type="button"
                  onClick={() => setScope('solo')}
                  aria-pressed={scope === 'solo'}
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 transition ${
                    scope === 'solo'
                      ? 'bg-[#22c58b] font-semibold text-[#06130e]'
                      : 'text-[#98a4b5] hover:text-[#f3f5f7]'
                  }`}
                >
                  <User className="h-3 w-3" />
                  <span>Solo</span>
                </button>
                <button
                  type="button"
                  onClick={() => setScope('household')}
                  aria-pressed={scope === 'household'}
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 transition ${
                    scope === 'household'
                      ? 'bg-[#22c58b] font-semibold text-[#06130e]'
                      : 'text-[#98a4b5] hover:text-[#f3f5f7]'
                  }`}
                >
                  <Users className="h-3 w-3" />
                  <span>Household</span>
                </button>
              </div>

              <button
                type="button"
                onClick={() => setFactFinderOpen(true)}
                aria-label="Search facts"
                title="Fact Finder (Cmd+K)"
                className="flex h-8 w-8 items-center justify-center rounded-full border border-[#1f2733] bg-[#11151b] text-[#98a4b5] transition hover:border-[#2d3848] hover:text-[#f3f5f7] md:hidden"
              >
                <Search className="h-3.5 w-3.5" />
              </button>

              <button
                type="button"
                onClick={() => void refreshData()}
                disabled={isBusy}
                aria-label="Refresh live data"
                title="Refresh live quotes & FX"
                className="flex h-8 w-8 items-center justify-center rounded-full border border-[#1f2733] bg-[#11151b] text-[#98a4b5] transition hover:border-[#2d3848] hover:text-[#f3f5f7] disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${isBusy ? 'animate-spin text-[#22c58b]' : ''}`} />
              </button>

              <button
                type="button"
                onClick={cycleCurrency}
                aria-label={`Switch display currency, currently ${currency}`}
                className="inline-flex items-center gap-1 rounded-full border border-[#1f2733] bg-[#11151b] px-2.5 py-1 text-xs font-semibold tabular-nums text-[#f3f5f7] transition hover:border-[#2d3848]"
              >
                <span className="text-[#22c58b]">{CURRENCY_SYMBOL[currency]}</span>
                <span>{currency}</span>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab('hub')}
                aria-label="Hub"
                aria-current={activeTab === 'hub' ? 'page' : undefined}
                title="Hub: Goals, MCP & Household Settings"
                className={`flex h-8 w-8 items-center justify-center rounded-full border transition md:hidden ${
                  activeTab === 'hub'
                    ? 'border-[#22c58b]/50 bg-[#22c58b]/15 text-[#22c58b]'
                    : 'border-[#1f2733] bg-[#11151b] text-[#98a4b5] hover:border-[#2d3848] hover:text-[#f3f5f7]'
                }`}
              >
                <Grid2x2 className="h-3.5 w-3.5" />
              </button>

              <button
                type="button"
                onClick={() => setProfileOpen(true)}
                aria-label={`Open profile for ${userName}`}
                className="flex h-8 w-8 items-center justify-center rounded-full bg-[#22c58b]/15 text-xs font-semibold text-[#22c58b] ring-1 ring-[#22c58b]/35 transition hover:bg-[#22c58b]/25"
              >
                {initials}
              </button>
            </div>
          </div>
          {isBusy && (
            <div
              role="status"
              aria-live="polite"
              className="border-t border-[#1f2733] bg-[#0d1015]/95"
            >
              <div className="h-0.5 w-full overflow-hidden bg-[#171d26]">
                <div className="h-full w-1/2 animate-pulse bg-[#22c58b]" />
              </div>
              {busyLabel && (
                <div className="mx-auto flex max-w-4xl items-center gap-1.5 px-4 py-1 text-[11px] text-[#98a4b5]">
                  <Loader2 className="h-3 w-3 animate-spin text-[#22c58b]" />
                  <span>{busyLabel}</span>
                </div>
              )}
            </div>
          )}
        </header>

        {toast && (
          <div
            role="status"
            aria-live="polite"
            className="fixed bottom-24 left-1/2 z-50 flex w-[calc(100%-2rem)] max-w-sm -translate-x-1/2 items-center justify-between gap-2 rounded-xl border px-3.5 py-2.5 text-xs font-medium shadow-xl shadow-black/50 md:bottom-6"
            style={{
              backgroundColor: '#11151b',
              borderColor:
                toast.type === 'error'
                  ? 'rgba(240,100,100,0.45)'
                  : toast.type === 'success'
                    ? 'rgba(34,197,139,0.4)'
                    : '#2d3848',
            }}
          >
            <div className="flex items-center gap-2">
              {toast.type === 'error' ? (
                <AlertCircle className="h-4 w-4 shrink-0 text-[#f06464]" />
              ) : (
                <CheckCircle2 className="h-4 w-4 shrink-0 text-[#22c58b]" />
              )}
              <span className="text-[#f3f5f7]">{toast.message}</span>
            </div>
            <button
              type="button"
              onClick={dismissToast}
              aria-label="Dismiss notification"
              className="rounded p-0.5 text-[#687588] hover:text-[#f3f5f7]"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {/* Scrollable Content */}
        <main className={`mx-auto w-full ${containerMaxWidth} flex-1 px-4 pb-28 pt-5 md:pb-10`}>
          {children}
        </main>
      </div>

      {/* Mobile Floating Quick-Add Button */}
      <button
        type="button"
        onClick={() => openQuickAdd(activeTab === 'brain' ? 'todo' : 'expense')}
        aria-label="Quick add entry"
        className="fixed bottom-20 right-4 z-30 flex h-12 w-12 items-center justify-center rounded-full bg-[#22c58b] text-[#06130e] shadow-lg shadow-black/40 transition active:scale-95 md:hidden"
      >
        <Plus className="h-6 w-6" />
      </button>

      {/* Mobile Bottom Tab Bar */}
      <nav
        aria-label="Mobile navigation"
        className="safe-bottom fixed inset-x-0 bottom-0 z-20 border-t border-[#1f2733] bg-[#0d1015]/95 backdrop-blur md:hidden"
      >
        <div className="mx-auto grid max-w-md grid-cols-6">
          {MOBILE_NAV_ITEMS.map(({ id, label, mobileLabel, icon: Icon }) => {
            const active = activeTab === id
            return (
              <button
                key={id}
                type="button"
                onClick={() => setActiveTab(id)}
                aria-current={active ? 'page' : undefined}
                className={`flex flex-col items-center justify-center gap-1 py-2 text-[11px] font-medium transition ${
                  active ? 'text-[#22c58b]' : 'text-[#687588]'
                }`}
              >
                <Icon className="h-5 w-5" />
                <span>{mobileLabel ?? label}</span>
              </button>
            )
          })}
        </div>
      </nav>

      {/* Global Cmd+K Fact Finder Palette */}
      <FactFinderPalette open={factFinderOpen} onClose={() => setFactFinderOpen(false)} />

      {/* Profile & Account Modal */}
      {profileOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Account profile"
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 sm:items-center sm:p-4"
        >
          <div className="w-full max-w-sm rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">Profile</h2>
              <button
                type="button"
                onClick={() => setProfileOpen(false)}
                aria-label="Close profile"
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-4 flex items-center gap-3 rounded-xl border border-[#1f2733] bg-[#090b0e] p-3.5">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-[#22c58b]/15 text-sm font-semibold text-[#22c58b] ring-1 ring-[#22c58b]/35">
                {initials}
              </div>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold text-[#f3f5f7]">{userName}</p>
                <p className="truncate text-xs text-[#98a4b5]">{userEmail}</p>
                <span className="mt-1 inline-block rounded-full bg-[#22c58b]/15 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider text-[#22c58b]">
                  {mode === 'live' ? 'AWS Live Sync' : 'Demo Mode'}
                </span>
              </div>
            </div>

            {householdMembers.length > 0 && (
              <div className="mt-4">
                <p className="text-xs font-semibold uppercase tracking-wider text-[#687588]">
                  Linked Household ({householdMembers.length})
                </p>
                <ul className="mt-2 space-y-1.5">
                  {householdMembers.map((m) => (
                    <li
                      key={m.user_id}
                      className="flex items-center justify-between rounded-lg bg-[#090b0e] px-3 py-2 text-xs"
                    >
                      <span className="font-medium text-[#f3f5f7]">{m.name}</span>
                      <span className="text-[#687588]">{m.email}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <button
              type="button"
              onClick={() => {
                setProfileOpen(false)
                logout()
              }}
              className="mt-5 flex w-full items-center justify-center gap-2 rounded-xl border border-[#f06464]/40 bg-[#f06464]/10 py-2.5 text-sm font-semibold text-[#f06464] transition hover:bg-[#f06464]/20"
            >
              <LogOut className="h-4 w-4" />
              Sign Out
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
