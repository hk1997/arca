import { useEffect, useState } from 'react'
import {
  Check,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  FileText,
  Lock,
  Pin,
  Plus,
  RefreshCw,
  Save,
  Shield,
  ShieldAlert,
  Trash2,
  X,
} from 'lucide-react'
import {
  DOCUMENT_CATEGORY_PRESETS,
  DOCUMENT_OWNER_PRESETS,
  type DocumentFactValue,
  type DocumentItem,
  type DocumentSensitivity,
} from '../data/mockData'
import { useArca } from '../state/arcaStore'

interface FactRow {
  id: string
  key: string
  value: string
}

function factsToRows(facts: Record<string, DocumentFactValue>): FactRow[] {
  return Object.entries(facts || {}).map(([k, v], idx) => ({
    id: `${idx}-${k}`,
    key: k,
    value: String(v),
  }))
}

export function DocumentInspectorDrawer({
  doc,
  onClose,
}: {
  doc: DocumentItem | null
  onClose: () => void
}) {
  const { updateDocument, deleteDocument, reextractDocument } = useArca()

  const [title, setTitle] = useState('')
  const [owner, setOwner] = useState('Household')
  const [category, setCategory] = useState('Other')
  const [taxYear, setTaxYear] = useState('Evergreen')
  const [issuer, setIssuer] = useState('')
  const [issueDate, setIssueDate] = useState('')
  const [expiryDate, setExpiryDate] = useState('')
  const [packetsText, setPacketsText] = useState('')
  const [keywordsText, setKeywordsText] = useState('')
  const [summary, setSummary] = useState('')
  const [sensitivity, setSensitivity] = useState<DocumentSensitivity>('mcp_readable')
  const [pinnedWallet, setPinnedWallet] = useState(false)
  const [factRows, setFactRows] = useState<FactRow[]>([])
  const [copiedRowId, setCopiedRowId] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!doc) return
    setTitle(doc.title)
    setOwner(doc.owner)
    setCategory(doc.category)
    setTaxYear(doc.taxYear)
    setIssuer(doc.issuer)
    setIssueDate(doc.issueDate || '')
    setExpiryDate(doc.expiryDate || '')
    setPacketsText(doc.packets.join(', '))
    setKeywordsText(doc.searchKeywords.join(', '))
    setSummary(doc.summary)
    setSensitivity(doc.sensitivity)
    setPinnedWallet(doc.pinnedWallet)
    setFactRows(factsToRows(doc.facts))
  }, [doc])

  if (!doc) return null

  const isImage = doc.mimeType.startsWith('image/')
  const isPdf = doc.mimeType === 'application/pdf'

  const buildFactsRecord = (): Record<string, DocumentFactValue> => {
    const out: Record<string, DocumentFactValue> = {}
    for (const row of factRows) {
      const k = row.key.trim().replace(/\s+/g, '_').toLowerCase()
      const v = row.value.trim()
      if (k && v) out[k] = v
    }
    return out
  }

  const handleSave = async (markVerified?: boolean) => {
    setSaving(true)
    try {
      await updateDocument(doc.id, {
        title: title.trim() || doc.title,
        owner: owner.trim() || 'Household',
        category: category.trim() || 'Other',
        taxYear: taxYear.trim() || 'Evergreen',
        issuer: issuer.trim(),
        issueDate: issueDate.trim() || null,
        expiryDate: expiryDate.trim() || null,
        packets: packetsText
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
        searchKeywords: keywordsText
          .split(',')
          .map((s) => s.trim().toLowerCase())
          .filter(Boolean),
        summary,
        sensitivity,
        pinnedWallet,
        facts: buildFactsRecord(),
        replaceFacts: true,
        ...(markVerified !== undefined ? { verified: markVerified } : {}),
      })
    } finally {
      setSaving(false)
    }
  }

  const copyValue = async (rowId: string, val: string) => {
    try {
      await navigator.clipboard.writeText(val)
    } catch {
      // ignore
    }
    setCopiedRowId(rowId)
    window.setTimeout(() => setCopiedRowId((p) => (p === rowId ? null : p)), 1500)
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`Inspect ${doc.title}`}
      className="fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-xs"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div className="flex h-full w-full max-w-5xl flex-col border-l border-[#1f2733] bg-[#0d1015] shadow-2xl">
        {/* Top Bar */}
        <div className="flex items-center justify-between gap-3 border-b border-[#1f2733] px-5 py-3.5">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <FileText className="h-4 w-4 shrink-0 text-[#22c58b]" />
              <h2 className="truncate text-base font-semibold text-[#f3f5f7]">{doc.title}</h2>
              {doc.verified ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-[#22c58b]/15 px-2 py-0.5 text-[10px] font-semibold text-[#22c58b]">
                  <CheckCircle2 className="h-3 w-3" />
                  Verified
                </span>
              ) : (
                <span className="rounded-full bg-[#f5b74f]/15 px-2 py-0.5 text-[10px] font-semibold text-[#f5b74f]">
                  Needs Verify
                </span>
              )}
            </div>
            <p className="mt-0.5 truncate text-xs text-[#687588]">
              {doc.filename} · {Math.max(1, Math.round(doc.sizeBytes / 1024))} KB · {doc.s3Key}
            </p>
          </div>
          <div className="flex items-center gap-2">
            {doc.downloadUrl && (
              <a
                href={doc.downloadUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 rounded-lg border border-[#243040] bg-[#151b24] px-3 py-1.5 text-xs font-medium text-[#f3f5f7] hover:border-[#22c58b]/50"
              >
                <Download className="h-3.5 w-3.5 text-[#22c58b]" />
                Download
              </a>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close document inspector"
              className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26] hover:text-[#f3f5f7]"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Split Body: Preview Left | Facts & Metadata Right */}
        <div className="grid min-h-0 flex-1 grid-cols-1 divide-y divide-[#1f2733] overflow-hidden lg:grid-cols-2 lg:divide-x lg:divide-y-0">
          {/* Left: Inline PDF/Image Viewer */}
          <div className="flex min-h-[260px] flex-col bg-[#090b0e] p-4 lg:min-h-0">
            <div className="mb-2 flex items-center justify-between text-xs text-[#98a4b5]">
              <span>Document Preview (15-min Presigned S3 URL)</span>
              {doc.previewUrl && (
                <a
                  href={doc.previewUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-[#22c58b] hover:underline"
                >
                  Open tab <ExternalLink className="h-3 w-3" />
                </a>
              )}
            </div>
            <div className="flex flex-1 items-center justify-center overflow-hidden rounded-xl border border-[#1f2733] bg-[#0d1117]">
              {doc.previewUrl && isImage ? (
                <img
                  src={doc.previewUrl}
                  alt={doc.title}
                  className="max-h-full max-w-full object-contain"
                />
              ) : doc.previewUrl && isPdf ? (
                <iframe
                  src={doc.previewUrl}
                  title={`Preview of ${doc.title}`}
                  className="h-full w-full border-0"
                />
              ) : (
                <div className="max-w-xs px-6 py-10 text-center">
                  <FileText className="mx-auto h-10 w-10 text-[#22c58b]/60" />
                  <p className="mt-3 text-sm font-medium text-[#f3f5f7]">{doc.filename}</p>
                  <p className="mt-1 text-xs text-[#687588]">
                    {doc.previewUrl
                      ? 'Inline preview unavailable for this file type. Use Download above.'
                      : 'Demo preview placeholder — in live mode, Arca renders the private S3 PDF/image inline via a 15-minute SigV4 presigned URL.'}
                  </p>
                </div>
              )}
            </div>
          </div>

          {/* Right: Editable Facts, Summary, Facets & Sensitivity */}
          <div className="flex flex-col overflow-y-auto p-5">
            <div className="space-y-4">
              <div>
                <label
                  htmlFor="inspector-title"
                  className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                >
                  Title
                </label>
                <input
                  id="inspector-title"
                  type="text"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-3 py-2 text-sm text-[#f3f5f7] focus:border-[#22c58b] focus:outline-none"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label
                    htmlFor="inspector-owner"
                    className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                  >
                    Owner
                  </label>
                  <select
                    id="inspector-owner"
                    value={
                      (DOCUMENT_OWNER_PRESETS as readonly string[]).includes(owner)
                        ? owner
                        : DOCUMENT_OWNER_PRESETS[0]
                    }
                    onChange={(e) => setOwner(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-2 text-xs text-[#f3f5f7] focus:border-[#22c58b] focus:outline-none"
                  >
                    {DOCUMENT_OWNER_PRESETS.map((p) => (
                      <option key={p} value={p}>
                        {p}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label
                    htmlFor="inspector-category"
                    className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                  >
                    Category
                  </label>
                  <select
                    id="inspector-category"
                    value={
                      (DOCUMENT_CATEGORY_PRESETS as readonly string[]).includes(category)
                        ? category
                        : 'Other'
                    }
                    onChange={(e) => setCategory(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-2 text-xs text-[#f3f5f7] focus:border-[#22c58b] focus:outline-none"
                  >
                    {DOCUMENT_CATEGORY_PRESETS.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label
                    htmlFor="inspector-tax-year"
                    className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                  >
                    Tax / Validity Year
                  </label>
                  <input
                    id="inspector-tax-year"
                    type="text"
                    value={taxYear}
                    onChange={(e) => setTaxYear(e.target.value)}
                    placeholder="FY 2024-25 or Evergreen"
                    className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-2 text-xs text-[#f3f5f7] focus:border-[#22c58b] focus:outline-none"
                  />
                </div>

                <div>
                  <label
                    htmlFor="inspector-issuer"
                    className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                  >
                    Issuer
                  </label>
                  <input
                    id="inspector-issuer"
                    type="text"
                    value={issuer}
                    onChange={(e) => setIssuer(e.target.value)}
                    placeholder="e.g. UK Home Office, HDFC ERGO"
                    className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-2 text-xs text-[#f3f5f7] focus:border-[#22c58b] focus:outline-none"
                  />
                </div>

                <div>
                  <label
                    htmlFor="inspector-issue-date"
                    className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                  >
                    Issue Date
                  </label>
                  <input
                    id="inspector-issue-date"
                    type="date"
                    value={issueDate}
                    onChange={(e) => setIssueDate(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-2 text-xs text-[#f3f5f7] focus:border-[#22c58b] focus:outline-none"
                  />
                </div>

                <div>
                  <label
                    htmlFor="inspector-expiry-date"
                    className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                  >
                    Expiry Date
                  </label>
                  <input
                    id="inspector-expiry-date"
                    type="date"
                    value={expiryDate}
                    onChange={(e) => setExpiryDate(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-2 text-xs text-[#f3f5f7] focus:border-[#22c58b] focus:outline-none"
                  />
                </div>
              </div>

              {/* MCP Sensitivity & Quick-Grab Pin */}
              <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-[#f3f5f7]">MCP Visibility Tier</span>
                  <button
                    type="button"
                    onClick={() => setPinnedWallet((p) => !p)}
                    aria-pressed={pinnedWallet}
                    className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-medium transition ${
                      pinnedWallet
                        ? 'border-[#22c58b]/50 bg-[#22c58b]/15 text-[#22c58b]'
                        : 'border-[#243040] bg-[#171d26] text-[#98a4b5]'
                    }`}
                  >
                    <Pin className="h-3 w-3" />
                    {pinnedWallet ? 'Pinned to Wallet' : 'Pin to Wallet'}
                  </button>
                </div>
                <div
                  role="group"
                  aria-label="MCP sensitivity tier"
                  className="mt-2.5 grid grid-cols-3 gap-1.5"
                >
                  {(
                    [
                      { id: 'mcp_readable', label: 'MCP: Full', icon: Shield },
                      { id: 'mcp_masked', label: 'MCP: Masked', icon: ShieldAlert },
                      { id: 'vault_only', label: 'Vault Only', icon: Lock },
                    ] as const
                  ).map(({ id, label, icon: Icon }) => {
                    const active = sensitivity === id
                    return (
                      <button
                        key={id}
                        type="button"
                        onClick={() => setSensitivity(id)}
                        aria-pressed={active}
                        className={`flex items-center justify-center gap-1 rounded-lg border px-2 py-1.5 text-xs font-medium transition ${
                          active
                            ? id === 'vault_only'
                              ? 'border-[#f06464]/50 bg-[#f06464]/15 text-[#f06464]'
                              : id === 'mcp_masked'
                                ? 'border-[#f5b74f]/50 bg-[#f5b74f]/15 text-[#f5b74f]'
                                : 'border-[#22c58b]/50 bg-[#22c58b]/15 text-[#22c58b]'
                            : 'border-[#243040] bg-[#0b0e13] text-[#98a4b5] hover:text-[#f3f5f7]'
                        }`}
                      >
                        <Icon className="h-3 w-3" />
                        {label}
                      </button>
                    )
                  })}
                </div>
                <p className="mt-2 text-[11px] text-[#687588]">
                  {sensitivity === 'mcp_readable'
                    ? 'Full facts, summary, and 15-min presigned links exposed to Gemini MCP.'
                    : sensitivity === 'mcp_masked'
                      ? 'MCP returns last-4 masked values (****5678), expiry dates, and Arca UI link only.'
                      : 'MCP sees title, owner, category, and expiry only — facts and S3 links hidden.'}
                </p>
              </div>

              {/* Editable Structured Facts */}
              <div>
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-[#687588]">
                    Extracted Facts ({factRows.length})
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      setFactRows((prev) => [
                        ...prev,
                        { id: `new-${Date.now()}`, key: '', value: '' },
                      ])
                    }
                    className="inline-flex items-center gap-1 text-xs font-medium text-[#22c58b] hover:underline"
                  >
                    <Plus className="h-3 w-3" /> Add Fact
                  </button>
                </div>
                <div className="mt-2 space-y-2">
                  {factRows.map((row) => (
                    <div key={row.id} className="flex items-center gap-1.5">
                      <input
                        type="text"
                        value={row.key}
                        onChange={(e) =>
                          setFactRows((prev) =>
                            prev.map((r) => (r.id === row.id ? { ...r, key: e.target.value } : r)),
                          )
                        }
                        placeholder="fact_key"
                        aria-label="Fact key"
                        className="w-2/5 rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-1.5 font-mono text-xs text-[#98a4b5] focus:border-[#22c58b] focus:outline-none"
                      />
                      <input
                        type="text"
                        value={row.value}
                        onChange={(e) =>
                          setFactRows((prev) =>
                            prev.map((r) =>
                              r.id === row.id ? { ...r, value: e.target.value } : r,
                            ),
                          )
                        }
                        placeholder="value"
                        aria-label="Fact value"
                        className="flex-1 rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-1.5 font-mono text-xs text-[#f3f5f7] focus:border-[#22c58b] focus:outline-none"
                      />
                      <button
                        type="button"
                        onClick={() => void copyValue(row.id, row.value)}
                        aria-label={`Copy ${row.key}`}
                        className="rounded-lg border border-[#243040] bg-[#151b24] p-1.5 text-[#98a4b5] hover:text-[#22c58b]"
                      >
                        {copiedRowId === row.id ? (
                          <Check className="h-3.5 w-3.5 text-[#22c58b]" />
                        ) : (
                          <Copy className="h-3.5 w-3.5" />
                        )}
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          setFactRows((prev) => prev.filter((r) => r.id !== row.id))
                        }
                        aria-label={`Remove ${row.key}`}
                        className="rounded-lg border border-[#243040] bg-[#151b24] p-1.5 text-[#687588] hover:text-[#f06464]"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ))}
                  {factRows.length === 0 && (
                    <p className="rounded-lg border border-dashed border-[#243040] p-3 text-center text-xs text-[#687588]">
                      No facts yet. Click “Add Fact” to index passport numbers, policies, or biomarkers.
                    </p>
                  )}
                </div>
              </div>

              {/* Summary */}
              <div>
                <label
                  htmlFor="inspector-summary"
                  className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                >
                  Summary (Markdown)
                </label>
                <textarea
                  id="inspector-summary"
                  rows={3}
                  value={summary}
                  onChange={(e) => setSummary(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-3 py-2 text-xs text-[#f3f5f7] focus:border-[#22c58b] focus:outline-none"
                />
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor="inspector-packets"
                    className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                  >
                    Packets (comma-separated)
                  </label>
                  <input
                    id="inspector-packets"
                    type="text"
                    value={packetsText}
                    onChange={(e) => setPacketsText(e.target.value)}
                    placeholder="ITR 2024-25, ILR 2028 Pack"
                    className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7] focus:border-[#22c58b] focus:outline-none"
                  />
                </div>
                <div>
                  <label
                    htmlFor="inspector-keywords"
                    className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                  >
                    BM25 Keywords
                  </label>
                  <input
                    id="inspector-keywords"
                    type="text"
                    value={keywordsText}
                    onChange={(e) => setKeywordsText(e.target.value)}
                    placeholder="papa, mom, sonet, e65"
                    className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7] focus:border-[#22c58b] focus:outline-none"
                  />
                </div>
              </div>
            </div>

            {/* Action Footer */}
            <div className="mt-6 flex flex-wrap items-center justify-between gap-2 border-t border-[#1f2733] pt-4">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => void reextractDocument(doc.id, false)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[#243040] bg-[#151b24] px-3 py-1.5 text-xs font-medium text-[#98a4b5] hover:text-[#f3f5f7]"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Re-Extract
                </button>
                <button
                  type="button"
                  onClick={() => void deleteDocument(doc.id)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[#f06464]/35 bg-[#f06464]/10 px-3 py-1.5 text-xs font-medium text-[#f06464] hover:bg-[#f06464]/20"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Delete
                </button>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleSave()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[#243040] bg-[#171d26] px-3.5 py-2 text-xs font-semibold text-[#f3f5f7] hover:border-[#22c58b]/50 disabled:opacity-50"
                >
                  <Save className="h-3.5 w-3.5" />
                  Save Changes
                </button>
                {!doc.verified && (
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => void handleSave(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#22c58b] px-4 py-2 text-xs font-semibold text-[#06130e] hover:bg-[#1eb37d] disabled:opacity-50"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Verify & Index
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
