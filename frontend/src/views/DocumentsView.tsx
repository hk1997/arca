import { useMemo, useState } from 'react'
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  Download,
  FileText,
  FolderKanban,
  LayoutGrid,
  List,
  Lock,
  Pin,
  Plus,
  Search,
  Shield,
  ShieldAlert,
  Sparkles,
  UploadCloud,
  X,
} from 'lucide-react'
import {
  DOCUMENT_CATEGORY_PRESETS,
  DOCUMENT_PARENTS_OWNERS,
  type DocumentItem,
  type DocumentSensitivity,
} from '../data/mockData'
import { DocumentInspectorDrawer } from '../components/DocumentInspectorDrawer'
import { DocumentUploadVerifyModal } from '../components/DocumentUploadVerifyModal'
import { useArca } from '../state/arcaStore'

type PersonPill = 'All' | 'Hardik' | 'Saumya' | 'Household' | 'Parents'

const PERSON_PILLS: PersonPill[] = ['All', 'Hardik', 'Saumya', 'Household', 'Parents']

function matchesPerson(docOwner: string, person: PersonPill, parentSub: string): boolean {
  if (person === 'All') return true
  if (person === 'Parents') {
    const isParent = (DOCUMENT_PARENTS_OWNERS as readonly string[]).includes(docOwner)
    if (!isParent) return false
    return parentSub === 'All Parents' || docOwner === parentSub
  }
  return docOwner.toLowerCase() === person.toLowerCase()
}

function sensitivityMeta(s: DocumentSensitivity) {
  if (s === 'vault_only') {
    return {
      label: 'Vault Only',
      icon: Lock,
      cls: 'border-[#f06464]/35 bg-[#f06464]/10 text-[#f06464]',
    }
  }
  if (s === 'mcp_masked') {
    return {
      label: 'MCP: Masked',
      icon: ShieldAlert,
      cls: 'border-[#f5b74f]/35 bg-[#f5b74f]/10 text-[#f5b74f]',
    }
  }
  return {
    label: 'MCP: Full',
    icon: Shield,
    cls: 'border-[#22c58b]/35 bg-[#22c58b]/10 text-[#22c58b]',
  }
}

export function DocumentsView() {
  const {
    documents,
    documentsLoading,
    selectedDocumentId,
    openDocumentInspector,
    closeDocumentInspector,
    upsertBrainItem,
  } = useArca()

  const [personFilter, setPersonFilter] = useState<PersonPill>('All')
  const [parentSubFilter, setParentSubFilter] = useState<string>('All Parents')
  const [categoryFilter, setCategoryFilter] = useState<string>('All')
  const [packetFilter, setPacketFilter] = useState<string | null>(null)
  const [onlyUnverified, setOnlyUnverified] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const [viewMode, setViewMode] = useState<'grid' | 'list'>('grid')
  const [expiryDismissed, setExpiryDismissed] = useState(false)
  const [todoCreatedIds, setTodoCreatedIds] = useState<Record<string, boolean>>({})
  const [copiedId, setCopiedId] = useState<string | null>(null)
  const [uploadModalOpen, setUploadModalOpen] = useState(false)

  const activeDocs = useMemo(
    () => documents.filter((d) => d.lifecycle !== 'archived'),
    [documents],
  )

  const personScopedDocs = useMemo(
    () => activeDocs.filter((d) => matchesPerson(d.owner, personFilter, parentSubFilter)),
    [activeDocs, personFilter, parentSubFilter],
  )

  // Quick-Grab Wallet Cards (pinned essentials)
  const walletCards = useMemo(
    () => personScopedDocs.filter((d) => d.pinnedWallet),
    [personScopedDocs],
  )

  // Expiring within 90 days (or already expired)
  const expiringDocs = useMemo(
    () =>
      activeDocs
        .filter((d) => d.daysRemaining !== null && d.daysRemaining <= 90)
        .sort((a, b) => (a.daysRemaining ?? 9999) - (b.daysRemaining ?? 9999)),
    [activeDocs],
  )

  // Live Category counts & Packets list
  const categoryCounts = useMemo(() => {
    const counts: Record<string, number> = {}
    for (const c of DOCUMENT_CATEGORY_PRESETS) counts[c] = 0
    for (const d of personScopedDocs) {
      counts[d.category] = (counts[d.category] ?? 0) + 1
    }
    return counts
  }, [personScopedDocs])

  const packetCounts = useMemo(() => {
    const counts: Record<string, number> = {}
    for (const d of personScopedDocs) {
      for (const p of d.packets) {
        counts[p] = (counts[p] ?? 0) + 1
      }
    }
    return Object.entries(counts).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  }, [personScopedDocs])

  const unverifiedCount = useMemo(
    () => activeDocs.filter((d) => !d.verified).length,
    [activeDocs],
  )

  const filteredDocs = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return personScopedDocs.filter((d) => {
      if (categoryFilter !== 'All' && d.category !== categoryFilter) return false
      if (packetFilter && !d.packets.includes(packetFilter)) return false
      if (onlyUnverified && d.verified) return false
      if (!q) return true
      const haystack = [
        d.title,
        d.owner,
        d.category,
        d.taxYear,
        d.issuer,
        d.summary,
        ...d.packets,
        ...d.searchKeywords,
        ...Object.entries(d.facts).flatMap(([k, v]) => [k, String(v)]),
      ]
        .join(' ')
        .toLowerCase()
      return q.split(/\s+/).every((tok) => haystack.includes(tok))
    })
  }, [personScopedDocs, categoryFilter, packetFilter, onlyUnverified, searchQuery])

  const inspectedDoc: DocumentItem | null = useMemo(
    () => documents.find((d) => d.id === selectedDocumentId) ?? null,
    [documents, selectedDocumentId],
  )

  const handleCopy = async (key: string, value: string) => {
    try {
      await navigator.clipboard.writeText(value)
    } catch {
      // ignore in restricted environments
    }
    setCopiedId(key)
    window.setTimeout(() => setCopiedId((prev) => (prev === key ? null : prev)), 1500)
  }

  const handleCreateRenewalTodo = async (doc: DocumentItem) => {
    const dueDate = doc.expiryDate || undefined
    await upsertBrainItem({
      type: 'todo',
      title: `Renew ${doc.title} (${doc.owner})`,
      content: `Document Hub expiry reminder for ${doc.title} (${doc.owner}). Issuer: ${doc.issuer || 'N/A'}. Expiry date: ${doc.expiryDate || 'TBD'}.`,
      date: dueDate,
      visibility: 'household',
      tags: ['documents', 'renewal'],
      searchKeywords: [doc.owner.toLowerCase(), doc.category.toLowerCase(), 'renewal', 'expiry'],
      metadata: {
        priority: doc.daysRemaining !== null && doc.daysRemaining <= 30 ? 'high' : 'medium',
        document_id: doc.id,
      },
    })
    setTodoCreatedIds((prev) => ({ ...prev, [doc.id]: true }))
  }

  return (
    <div className="space-y-5">
      {/* Header + Person Switcher Strip */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-[#f3f5f7]">Document Hub</h1>
          <p className="text-xs text-[#98a4b5]">
            S3-backed, facts-first family vault with instant MCP retrieval & expiry tracking
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {unverifiedCount > 0 && (
            <button
              type="button"
              onClick={() => setUploadModalOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#f5b74f]/40 bg-[#f5b74f]/10 px-3 py-2 text-xs font-semibold text-[#f5b74f] hover:bg-[#f5b74f]/20"
            >
              <Sparkles className="h-3.5 w-3.5" />
              Verify Queue ({unverifiedCount})
            </button>
          )}
          <button
            type="button"
            onClick={() => setUploadModalOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#22c58b] px-3.5 py-2 text-xs font-semibold text-[#06130e] transition hover:bg-[#1eb37d]"
          >
            <UploadCloud className="h-4 w-4" />
            Upload Docs
          </button>
        </div>
      </div>

      {/* Person Switcher Segmented Pills */}
      <div className="flex flex-wrap items-center gap-2">
        <div
          role="group"
          aria-label="Person Switcher"
          className="inline-flex flex-wrap items-center gap-1 rounded-xl border border-[#1f2733] bg-[#11151b] p-1"
        >
          {PERSON_PILLS.map((pill) => {
            const active = personFilter === pill
            return (
              <button
                key={pill}
                type="button"
                onClick={() => {
                  setPersonFilter(pill)
                  setParentSubFilter('All Parents')
                }}
                aria-pressed={active}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  active
                    ? 'bg-[#22c58b] text-[#06130e]'
                    : 'text-[#98a4b5] hover:bg-[#171d26] hover:text-[#f3f5f7]'
                }`}
              >
                {pill}
              </button>
            )
          })}
        </div>

        {personFilter === 'Parents' && (
          <div
            role="group"
            aria-label="Parent filter"
            className="inline-flex flex-wrap items-center gap-1 rounded-xl border border-[#1f2733] bg-[#0e1218] p-1"
          >
            {(['All Parents', ...DOCUMENT_PARENTS_OWNERS] as const).map((sub) => (
              <button
                key={sub}
                type="button"
                onClick={() => setParentSubFilter(sub)}
                aria-pressed={parentSubFilter === sub}
                className={`rounded-lg px-2.5 py-1 text-[11px] font-medium transition ${
                  parentSubFilter === sub
                    ? 'bg-[#1c2533] text-[#22c58b] ring-1 ring-[#22c58b]/40'
                    : 'text-[#98a4b5] hover:text-[#f3f5f7]'
                }`}
              >
                {sub}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Horizontal Quick-Grab Wallet Cards */}
      {walletCards.length > 0 && (
        <section aria-label="Quick-Grab Wallet Cards">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#98a4b5]">
              <Pin className="h-3.5 w-3.5 text-[#22c58b]" />
              Quick-Grab Wallet
            </h2>
            <span className="text-[11px] text-[#687588]">1-tap copy & PDF download</span>
          </div>
          <div className="flex gap-3 overflow-x-auto pb-1">
            {walletCards.map((doc) => {
              const topFacts = Object.entries(doc.facts).slice(0, 2)
              return (
                <div
                  key={doc.id}
                  className="flex min-w-[260px] max-w-[290px] shrink-0 flex-col justify-between rounded-2xl border border-[#243040] bg-gradient-to-br from-[#131923] to-[#0e1218] p-3.5 transition hover:border-[#22c58b]/50"
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => openDocumentInspector(doc.id)}
                        className="min-w-0 text-left"
                      >
                        <p className="truncate text-sm font-semibold text-[#f3f5f7] hover:text-[#22c58b]">
                          {doc.title}
                        </p>
                        <p className="text-[11px] text-[#98a4b5]">
                          {doc.owner} · {doc.category}
                        </p>
                      </button>
                      {doc.downloadUrl ? (
                        <a
                          href={doc.downloadUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          aria-label={`Download PDF ${doc.title}`}
                          className="rounded-lg border border-[#243040] bg-[#171d26] p-1.5 text-[#98a4b5] hover:border-[#22c58b]/50 hover:text-[#22c58b]"
                        >
                          <Download className="h-3.5 w-3.5" />
                        </a>
                      ) : (
                        <button
                          type="button"
                          onClick={() => openDocumentInspector(doc.id)}
                          aria-label={`Download PDF ${doc.title}`}
                          className="rounded-lg border border-[#243040] bg-[#171d26] p-1.5 text-[#98a4b5] hover:border-[#22c58b]/50 hover:text-[#22c58b]"
                        >
                          <Download className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>

                    <div className="mt-3 space-y-1.5">
                      {topFacts.map(([k, v]) => {
                        const val = String(v)
                        const copyKey = `wallet:${doc.id}:${k}`
                        const copied = copiedId === copyKey
                        return (
                          <button
                            key={k}
                            type="button"
                            onClick={() => void handleCopy(copyKey, val)}
                            aria-label={`Copy ${k.replace(/_/g, ' ')} from ${doc.title}`}
                            className="flex w-full items-center justify-between gap-2 rounded-lg border border-[#1f2733] bg-[#090b0e]/80 px-2.5 py-1.5 text-left text-xs transition hover:border-[#22c58b]/50"
                          >
                            <div className="min-w-0">
                              <span className="block text-[9px] uppercase tracking-wider text-[#687588]">
                                {k.replace(/_/g, ' ')}
                              </span>
                              <span className="block truncate font-mono font-medium text-[#f3f5f7]">
                                {val}
                              </span>
                            </div>
                            {copied ? (
                              <Check className="h-3.5 w-3.5 shrink-0 text-[#22c58b]" />
                            ) : (
                              <Copy className="h-3.5 w-3.5 shrink-0 text-[#687588]" />
                            )}
                          </button>
                        )
                      })}
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        </section>
      )}

      {/* Dismissible Expiry Radar Banner (< 90 days) */}
      {!expiryDismissed && expiringDocs.length > 0 && (
        <section
          aria-label="Expiry Radar"
          className="rounded-2xl border border-[#f5b74f]/35 bg-[#f5b74f]/8 p-4"
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-2.5">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#f5b74f]" />
              <div>
                <h2 className="text-sm font-semibold text-[#f3f5f7]">
                  Expiry Radar · {expiringDocs.length} document
                  {expiringDocs.length === 1 ? '' : 's'} due within 90 days
                </h2>
                <p className="text-xs text-[#98a4b5]">
                  Renew ahead of deadlines or convert directly into a Second Brain todo.
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setExpiryDismissed(true)}
              aria-label="Dismiss Expiry Radar"
              className="rounded-lg p-1 text-[#98a4b5] hover:bg-[#171d26] hover:text-[#f3f5f7]"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="mt-3 space-y-2">
            {expiringDocs.slice(0, 4).map((doc) => {
              const created = Boolean(todoCreatedIds[doc.id])
              return (
                <div
                  key={doc.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#1f2733] bg-[#0e1218]/90 px-3 py-2 text-xs"
                >
                  <button
                    type="button"
                    onClick={() => openDocumentInspector(doc.id)}
                    className="flex min-w-0 flex-wrap items-center gap-2 text-left"
                  >
                    <span className="font-semibold text-[#f3f5f7] hover:text-[#22c58b]">
                      {doc.title}
                    </span>
                    <span className="rounded-full bg-[#171d26] px-2 py-0.5 text-[10px] text-[#98a4b5]">
                      {doc.owner}
                    </span>
                    <span
                      className={`font-mono text-[11px] font-semibold ${
                        (doc.daysRemaining ?? 0) <= 30 ? 'text-[#f06464]' : 'text-[#f5b74f]'
                      }`}
                    >
                      {doc.expiryDate} (
                      {(doc.daysRemaining ?? 0) < 0
                        ? `${Math.abs(doc.daysRemaining ?? 0)}d overdue`
                        : `${doc.daysRemaining}d left`}
                      )
                    </span>
                  </button>
                  <button
                    type="button"
                    disabled={created}
                    onClick={() => void handleCreateRenewalTodo(doc)}
                    className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-semibold transition ${
                      created
                        ? 'border border-[#22c58b]/40 bg-[#22c58b]/15 text-[#22c58b]'
                        : 'border border-[#243040] bg-[#171d26] text-[#f3f5f7] hover:border-[#22c58b]/50 hover:text-[#22c58b]'
                    }`}
                  >
                    {created ? (
                      <>
                        <Check className="h-3 w-3" /> Todo Added
                      </>
                    ) : (
                      <>
                        <Plus className="h-3 w-3" /> Create Todo
                      </>
                    )}
                  </button>
                </div>
              )
            })}
          </div>
        </section>
      )}

      {/* Main Workspace: Left Rail (Categories + Packets) & Main Pane */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left Rail */}
        <aside className="space-y-4 lg:col-span-3">
          <div className="rounded-2xl border border-[#1f2733] bg-[#11151b] p-3">
            <h2 className="px-2 text-[11px] font-semibold uppercase tracking-wider text-[#687588]">
              Categories
            </h2>
            <ul className="mt-2 space-y-0.5">
              <li>
                <button
                  type="button"
                  onClick={() => {
                    setCategoryFilter('All')
                    setPacketFilter(null)
                    setOnlyUnverified(false)
                  }}
                  className={`flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                    categoryFilter === 'All' && !packetFilter && !onlyUnverified
                      ? 'bg-[#171d26] text-[#22c58b]'
                      : 'text-[#98a4b5] hover:bg-[#171d26]/60 hover:text-[#f3f5f7]'
                  }`}
                >
                  <span>All Documents</span>
                  <span className="tabular-nums text-[11px] text-[#687588]">
                    {personScopedDocs.length}
                  </span>
                </button>
              </li>
              {DOCUMENT_CATEGORY_PRESETS.map((cat) => {
                const count = categoryCounts[cat] ?? 0
                const active = categoryFilter === cat && !packetFilter
                return (
                  <li key={cat}>
                    <button
                      type="button"
                      onClick={() => {
                        setCategoryFilter(cat)
                        setPacketFilter(null)
                        setOnlyUnverified(false)
                      }}
                      className={`flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                        active
                          ? 'bg-[#171d26] text-[#22c58b]'
                          : 'text-[#98a4b5] hover:bg-[#171d26]/60 hover:text-[#f3f5f7]'
                      }`}
                    >
                      <span className="truncate">{cat}</span>
                      <span className="tabular-nums text-[11px] text-[#687588]">{count}</span>
                    </button>
                  </li>
                )
              })}
            </ul>
          </div>

          <div className="rounded-2xl border border-[#1f2733] bg-[#11151b] p-3">
            <h2 className="flex items-center gap-1.5 px-2 text-[11px] font-semibold uppercase tracking-wider text-[#687588]">
              <FolderKanban className="h-3.5 w-3.5 text-[#22c58b]" />
              Packets
            </h2>
            {packetCounts.length === 0 ? (
              <p className="mt-2 px-2 text-xs text-[#687588]">No packets in current filter.</p>
            ) : (
              <ul className="mt-2 space-y-0.5">
                {packetCounts.map(([pkt, count]) => {
                  const active = packetFilter === pkt
                  return (
                    <li key={pkt}>
                      <button
                        type="button"
                        onClick={() => {
                          setPacketFilter(active ? null : pkt)
                          setCategoryFilter('All')
                          setOnlyUnverified(false)
                        }}
                        className={`flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                          active
                            ? 'bg-[#171d26] text-[#22c58b]'
                            : 'text-[#98a4b5] hover:bg-[#171d26]/60 hover:text-[#f3f5f7]'
                        }`}
                      >
                        <span className="truncate">{pkt}</span>
                        <span className="tabular-nums text-[11px] text-[#687588]">{count}</span>
                      </button>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        </aside>

        {/* Main Pane */}
        <div className="space-y-4 lg:col-span-9">
          {/* Toolbar */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative min-w-[200px] flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[#687588]" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Filter by title, fact, keyword (papa, sonet, e65)…"
                aria-label="Filter documents"
                className="w-full rounded-xl border border-[#1f2733] bg-[#11151b] py-2 pl-9 pr-3 text-xs text-[#f3f5f7] placeholder-[#687588] focus:border-[#22c58b] focus:outline-none"
              />
            </div>
            <button
              type="button"
              onClick={() => setOnlyUnverified((v) => !v)}
              aria-pressed={onlyUnverified}
              className={`rounded-xl border px-3 py-2 text-xs font-medium transition ${
                onlyUnverified
                  ? 'border-[#f5b74f]/50 bg-[#f5b74f]/15 text-[#f5b74f]'
                  : 'border-[#1f2733] bg-[#11151b] text-[#98a4b5] hover:text-[#f3f5f7]'
              }`}
            >
              Needs Verify ({unverifiedCount})
            </button>
            <div className="inline-flex rounded-xl border border-[#1f2733] bg-[#11151b] p-0.5">
              <button
                type="button"
                onClick={() => setViewMode('grid')}
                aria-label="Grid view"
                aria-pressed={viewMode === 'grid'}
                className={`rounded-lg p-1.5 ${
                  viewMode === 'grid' ? 'bg-[#171d26] text-[#22c58b]' : 'text-[#687588]'
                }`}
              >
                <LayoutGrid className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => setViewMode('list')}
                aria-label="List view"
                aria-pressed={viewMode === 'list'}
                className={`rounded-lg p-1.5 ${
                  viewMode === 'list' ? 'bg-[#171d26] text-[#22c58b]' : 'text-[#687588]'
                }`}
              >
                <List className="h-4 w-4" />
              </button>
            </div>
          </div>

          {documentsLoading && filteredDocs.length === 0 ? (
            <div className="rounded-2xl border border-[#1f2733] bg-[#11151b] p-10 text-center text-xs text-[#687588]">
              Loading Document Hub…
            </div>
          ) : filteredDocs.length === 0 ? (
            <div className="rounded-2xl border border-[#1f2733] bg-[#11151b] p-10 text-center">
              <FileText className="mx-auto h-8 w-8 text-[#687588]" />
              <p className="mt-2 text-sm font-medium text-[#f3f5f7]">No matching documents</p>
              <p className="mt-1 text-xs text-[#687588]">
                Clear active filters or upload a PDF/image to auto-extract facts.
              </p>
            </div>
          ) : (
            <div
              className={
                viewMode === 'grid'
                  ? 'grid grid-cols-1 gap-3 sm:grid-cols-2'
                  : 'flex flex-col gap-2.5'
              }
            >
              {filteredDocs.map((doc) => {
                const sens = sensitivityMeta(doc.sensitivity)
                const SensIcon = sens.icon
                const factList = Object.entries(doc.facts).slice(0, 3)
                return (
                  <article
                    key={doc.id}
                    className="group flex flex-col justify-between rounded-2xl border border-[#1f2733] bg-[#11151b] p-4 transition hover:border-[#2d3848]"
                  >
                    <div>
                      <div className="flex items-start justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => openDocumentInspector(doc.id)}
                          className="min-w-0 flex-1 text-left"
                        >
                          <h3 className="truncate text-sm font-semibold text-[#f3f5f7] group-hover:text-[#22c58b]">
                            {doc.title}
                          </h3>
                          {doc.issuer && (
                            <p className="mt-0.5 truncate text-[11px] text-[#687588]">
                              {doc.issuer}
                            </p>
                          )}
                        </button>
                        <span
                          className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium ${sens.cls}`}
                        >
                          <SensIcon className="h-2.5 w-2.5" />
                          {sens.label}
                        </span>
                      </div>

                      {/* Facet Pills */}
                      <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                        <span className="rounded-full bg-[#1a2230] px-2 py-0.5 text-[10px] font-medium text-[#f3f5f7]">
                          {doc.owner}
                        </span>
                        <span className="rounded-full bg-[#171d26] px-2 py-0.5 text-[10px] text-[#98a4b5]">
                          {doc.taxYear}
                        </span>
                        <span className="rounded-full bg-[#171d26] px-2 py-0.5 text-[10px] text-[#687588]">
                          {doc.category}
                        </span>
                        {doc.verified ? (
                          <span className="inline-flex items-center gap-0.5 rounded-full bg-[#22c58b]/12 px-2 py-0.5 text-[10px] font-medium text-[#22c58b]">
                            <CheckCircle2 className="h-2.5 w-2.5" />
                            Verified
                          </span>
                        ) : (
                          <span className="rounded-full bg-[#f5b74f]/15 px-2 py-0.5 text-[10px] font-medium text-[#f5b74f]">
                            Needs Verify
                          </span>
                        )}
                      </div>

                      {/* Inline Top Facts */}
                      {factList.length > 0 && (
                        <div className="mt-3 flex flex-wrap gap-1.5">
                          {factList.map(([k, v]) => {
                            const val = String(v)
                            const keyId = `card:${doc.id}:${k}`
                            const copied = copiedId === keyId
                            return (
                              <button
                                key={k}
                                type="button"
                                onClick={() => void handleCopy(keyId, val)}
                                className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#0b0e13] px-2 py-1 text-[11px] hover:border-[#22c58b]/50"
                              >
                                <span className="text-[#687588]">{k.replace(/_/g, ' ')}:</span>
                                <span className="font-mono font-medium text-[#f3f5f7]">
                                  {val}
                                </span>
                                {copied ? (
                                  <Check className="h-3 w-3 text-[#22c58b]" />
                                ) : (
                                  <Copy className="h-3 w-3 text-[#687588]" />
                                )}
                              </button>
                            )
                          })}
                        </div>
                      )}
                    </div>

                    <div className="mt-3 flex items-center justify-between border-t border-[#1a212c] pt-2.5 text-[11px]">
                      <span className="text-[#687588]">
                        {doc.expiryDate ? (
                          <>
                            Exp{' '}
                            <span
                              className={
                                doc.daysRemaining !== null && doc.daysRemaining <= 90
                                  ? 'font-mono font-semibold text-[#f5b74f]'
                                  : 'font-mono text-[#98a4b5]'
                              }
                            >
                              {doc.expiryDate}
                            </span>
                          </>
                        ) : (
                          'No expiry'
                        )}
                      </span>
                      <button
                        type="button"
                        onClick={() => openDocumentInspector(doc.id)}
                        className="font-semibold text-[#22c58b] hover:underline"
                      >
                        Inspect →
                      </button>
                    </div>
                  </article>
                )
              })}
            </div>
          )}
        </div>
      </div>

      {/* Right-Side Split Document Inspector */}
      <DocumentInspectorDrawer doc={inspectedDoc} onClose={closeDocumentInspector} />

      {/* Drag-and-Drop Upload & Verify Split Modal */}
      <DocumentUploadVerifyModal
        open={uploadModalOpen}
        onClose={() => setUploadModalOpen(false)}
      />
    </div>
  )
}
