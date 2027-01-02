import { useEffect, useRef, useState } from 'react'
import {
  Check,
  Copy,
  Eye,
  FileText,
  Lock,
  Search,
  Shield,
  ShieldAlert,
  Sparkles,
  X,
} from 'lucide-react'
import type { DocumentItem, DocumentSensitivity } from '../data/mockData'
import { useArca } from '../state/arcaStore'

function sensitivityBadge(sensitivity: DocumentSensitivity) {
  if (sensitivity === 'vault_only') {
    return {
      label: 'Vault Only',
      icon: Lock,
      cls: 'border-[#f06464]/35 bg-[#f06464]/10 text-[#f06464]',
    }
  }
  if (sensitivity === 'mcp_masked') {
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

export function FactFinderPalette({
  open,
  onClose,
}: {
  open: boolean
  onClose: () => void
}) {
  const { searchDocuments, openDocumentInspector } = useArca()
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<DocumentItem[]>([])
  const [loading, setLoading] = useState(false)
  const [copiedKey, setCopiedKey] = useState<string | null>(null)
  const inputRef = useRef<HTMLInputElement | null>(null)

  useEffect(() => {
    if (!open) return
    setQuery('')
    window.setTimeout(() => inputRef.current?.focus(), 20)
  }, [open])

  useEffect(() => {
    if (!open) return
    let cancelled = false
    setLoading(true)
    const timer = window.setTimeout(() => {
      void searchDocuments(query).then((rows) => {
        if (!cancelled) {
          setResults(rows)
          setLoading(false)
        }
      })
    }, 80)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [open, query, searchDocuments])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        onClose()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!open) return null

  const copyFact = async (uniqueId: string, value: string) => {
    try {
      await navigator.clipboard.writeText(value)
    } catch {
      // Clipboard fallback ignored in restricted contexts
    }
    setCopiedKey(uniqueId)
    window.setTimeout(() => {
      setCopiedKey((prev) => (prev === uniqueId ? null : prev))
    }, 1500)
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Fact Finder"
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/75 px-4 pt-16 backdrop-blur-sm sm:pt-24"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div className="w-full max-w-2xl overflow-hidden rounded-2xl border border-[#243040] bg-[#0e1218] shadow-2xl shadow-black/70">
        <div className="flex items-center gap-3 border-b border-[#1f2733] px-4 py-3">
          <Search className="h-4 w-4 shrink-0 text-[#22c58b]" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Find any family document fact… (passport, papa, sonet, e65, policy)"
            aria-label="Search document facts"
            className="w-full bg-transparent text-sm text-[#f3f5f7] placeholder-[#687588] focus:outline-none"
          />
          <kbd className="hidden rounded border border-[#243040] bg-[#151b24] px-1.5 py-0.5 text-[10px] font-medium text-[#98a4b5] sm:inline">
            ESC
          </kbd>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close Fact Finder"
            className="rounded-lg p-1 text-[#98a4b5] hover:bg-[#171d26] hover:text-[#f3f5f7]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-[65vh] overflow-y-auto p-3">
          {loading && results.length === 0 ? (
            <div className="py-10 text-center text-xs text-[#687588]">Searching facts index…</div>
          ) : results.length === 0 ? (
            <div className="py-10 text-center">
              <Sparkles className="mx-auto h-6 w-6 text-[#687588]" />
              <p className="mt-2 text-sm font-medium text-[#98a4b5]">No matching document facts</p>
              <p className="mt-1 text-xs text-[#687588]">
                Try a keyword like passport, papa, mom, sonet, e65, or an ID number.
              </p>
            </div>
          ) : (
            <ul className="space-y-2.5">
              {results.slice(0, 12).map((doc) => {
                const badge = sensitivityBadge(doc.sensitivity)
                const BadgeIcon = badge.icon
                const factEntries = Object.entries(doc.facts || {})
                return (
                  <li
                    key={doc.id}
                    className="rounded-xl border border-[#1f2733] bg-[#121720] p-3 transition hover:border-[#2d3848]"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <FileText className="h-3.5 w-3.5 shrink-0 text-[#22c58b]" />
                          <span className="truncate text-sm font-semibold text-[#f3f5f7]">
                            {doc.title}
                          </span>
                          <span className="rounded-full bg-[#1a2230] px-2 py-0.5 text-[10px] font-medium text-[#98a4b5]">
                            {doc.owner}
                          </span>
                          <span className="rounded-full bg-[#171d26] px-2 py-0.5 text-[10px] text-[#687588]">
                            {doc.category}
                          </span>
                          <span
                            className={`inline-flex items-center gap-1 rounded-full border px-1.5 py-0.5 text-[10px] font-medium ${badge.cls}`}
                          >
                            <BadgeIcon className="h-2.5 w-2.5" />
                            {badge.label}
                          </span>
                        </div>
                        {doc.expiryDate && (
                          <p className="mt-1 text-[11px] text-[#98a4b5]">
                            Expires <span className="font-mono text-[#f3f5f7]">{doc.expiryDate}</span>
                            {doc.daysRemaining !== null && (
                              <span
                                className={`ml-1.5 ${
                                  doc.daysRemaining <= 30
                                    ? 'text-[#f06464]'
                                    : doc.daysRemaining <= 90
                                      ? 'text-[#f5b74f]'
                                      : 'text-[#687588]'
                                }`}
                              >
                                ({doc.daysRemaining < 0 ? `${Math.abs(doc.daysRemaining)}d overdue` : `${doc.daysRemaining}d left`})
                              </span>
                            )}
                          </p>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          openDocumentInspector(doc.id)
                          onClose()
                        }}
                        className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-[#243040] bg-[#171d26] px-2.5 py-1 text-xs font-medium text-[#f3f5f7] transition hover:border-[#22c58b]/50 hover:text-[#22c58b]"
                      >
                        <Eye className="h-3 w-3" />
                        Inspect
                      </button>
                    </div>

                    {factEntries.length > 0 && (
                      <div className="mt-2.5 flex flex-wrap gap-1.5">
                        {factEntries.slice(0, 6).map(([k, v]) => {
                          const valStr = String(v)
                          const copyId = `${doc.id}:${k}`
                          const isCopied = copiedKey === copyId
                          return (
                            <button
                              key={k}
                              type="button"
                              onClick={() => void copyFact(copyId, valStr)}
                              aria-label={`Copy ${k.replace(/_/g, ' ')} ${valStr}`}
                              className="group inline-flex items-center gap-1.5 rounded-lg border border-[#243040] bg-[#0b0e13] px-2.5 py-1 text-left text-xs transition hover:border-[#22c58b]/50"
                            >
                              <span className="text-[10px] uppercase tracking-wider text-[#687588]">
                                {k.replace(/_/g, ' ')}:
                              </span>
                              <span className="font-mono font-medium text-[#f3f5f7]">
                                {valStr}
                              </span>
                              {isCopied ? (
                                <Check className="h-3 w-3 text-[#22c58b]" />
                              ) : (
                                <Copy className="h-3 w-3 text-[#687588] group-hover:text-[#22c58b]" />
                              )}
                            </button>
                          )
                        })}
                      </div>
                    )}
                  </li>
                )
              })}
            </ul>
          )}
        </div>

        <div className="flex items-center justify-between border-t border-[#1f2733] bg-[#0b0e13] px-4 py-2 text-[11px] text-[#687588]">
          <span>Click any fact pill to copy immediately without opening files</span>
          <span>{results.length} matches</span>
        </div>
      </div>
    </div>
  )
}
