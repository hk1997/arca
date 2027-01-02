import { useEffect, useMemo, useRef, useState } from 'react'
import {
  CheckCircle2,
  FileText,
  Sparkles,
  UploadCloud,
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

export function DocumentUploadVerifyModal({
  open,
  onClose,
}: {
  open: boolean
  onClose: () => void
}) {
  const { documents, uploadDocument, updateDocument } = useArca()
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const [dragging, setDragging] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [selectedId, setSelectedId] = useState<string | null>(null)

  const unverifiedQueue = useMemo(
    () => documents.filter((d) => !d.verified && d.lifecycle !== 'archived'),
    [documents],
  )

  const activeDoc: DocumentItem | null = useMemo(() => {
    if (unverifiedQueue.length === 0) return null
    return unverifiedQueue.find((d) => d.id === selectedId) ?? unverifiedQueue[0]
  }, [unverifiedQueue, selectedId])

  const [title, setTitle] = useState('')
  const [owner, setOwner] = useState('Household')
  const [category, setCategory] = useState('Other')
  const [taxYear, setTaxYear] = useState('Evergreen')
  const [expiryDate, setExpiryDate] = useState('')
  const [sensitivity, setSensitivity] = useState<DocumentSensitivity>('mcp_readable')
  const [summary, setSummary] = useState('')
  const [factsJson, setFactsJson] = useState<Array<{ key: string; value: string }>>([])

  useEffect(() => {
    if (!activeDoc) return
    setTitle(activeDoc.title)
    setOwner(activeDoc.owner)
    setCategory(activeDoc.category)
    setTaxYear(activeDoc.taxYear)
    setExpiryDate(activeDoc.expiryDate || '')
    setSensitivity(activeDoc.sensitivity)
    setSummary(activeDoc.summary)
    setFactsJson(
      Object.entries(activeDoc.facts || {}).map(([k, v]) => ({ key: k, value: String(v) })),
    )
  }, [activeDoc])

  if (!open) return null

  const handleFiles = async (fileList: FileList | File[]) => {
    const files = Array.from(fileList)
    if (files.length === 0) return
    setUploading(true)
    try {
      let lastId: string | null = null
      for (const file of files) {
        const created = await uploadDocument(file, { autoExtract: true })
        if (created) lastId = created.id
      }
      if (lastId) setSelectedId(lastId)
    } finally {
      setUploading(false)
    }
  }

  const handleVerify = async () => {
    if (!activeDoc) return
    const facts: Record<string, DocumentFactValue> = {}
    for (const row of factsJson) {
      const k = row.key.trim().replace(/\s+/g, '_').toLowerCase()
      const v = row.value.trim()
      if (k && v) facts[k] = v
    }
    await updateDocument(activeDoc.id, {
      title: title.trim() || activeDoc.title,
      owner,
      category,
      taxYear: taxYear.trim() || 'Evergreen',
      expiryDate: expiryDate.trim() || null,
      sensitivity,
      summary,
      facts,
      replaceFacts: true,
      verified: true,
    })
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Upload and Verify Queue"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div className="flex max-h-[90vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-[#243040] bg-[#0d1015] shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-[#1f2733] px-5 py-3.5">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold text-[#f3f5f7]">
              <Sparkles className="h-4 w-4 text-[#22c58b]" />
              Upload & Verify Queue
            </h2>
            <p className="text-xs text-[#687588]">
              Drop PDFs or images to auto-extract facts, review side-by-side, and click Verify & Index.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close upload and verify modal"
            className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26] hover:text-[#f3f5f7]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Batch Drag-and-Drop Zone */}
        <div className="border-b border-[#1f2733] bg-[#0a0d12] px-5 py-3">
          <div
            onDragOver={(e) => {
              e.preventDefault()
              setDragging(true)
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault()
              setDragging(false)
              if (e.dataTransfer.files?.length) {
                void handleFiles(e.dataTransfer.files)
              }
            }}
            className={`flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-4 py-5 text-center transition sm:flex-row sm:justify-between sm:text-left ${
              dragging
                ? 'border-[#22c58b] bg-[#22c58b]/10'
                : 'border-[#243040] bg-[#11151b]/70 hover:border-[#324258]'
            }`}
          >
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#22c58b]/15 text-[#22c58b]">
                <UploadCloud className="h-5 w-5" />
              </div>
              <div>
                <p className="text-sm font-medium text-[#f3f5f7]">
                  {uploading ? 'Uploading & running OCR extraction…' : 'Drop PDFs or images here'}
                </p>
                <p className="text-xs text-[#687588]">
                  Supports PDF, PNG, JPG, WEBP, HEIC, TXT, CSV (up to 10 MB per file in browser)
                </p>
              </div>
            </div>
            <div className="mt-3 sm:mt-0">
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept=".pdf,image/*,.txt,.csv"
                aria-label="Choose document files"
                onChange={(e) => {
                  if (e.target.files?.length) {
                    void handleFiles(e.target.files)
                    e.target.value = ''
                  }
                }}
                className="hidden"
              />
              <button
                type="button"
                disabled={uploading}
                onClick={() => fileInputRef.current?.click()}
                className="rounded-lg bg-[#22c58b] px-3.5 py-2 text-xs font-semibold text-[#06130e] hover:bg-[#1eb37d] disabled:opacity-50"
              >
                Select Files
              </button>
            </div>
          </div>
        </div>

        {/* Split Verify Review Screen */}
        <div className="grid min-h-0 flex-1 grid-cols-1 divide-y divide-[#1f2733] overflow-hidden md:grid-cols-12 md:divide-x md:divide-y-0">
          {/* Queue List */}
          <div className="overflow-y-auto p-3 md:col-span-4">
            <p className="mb-2 px-1 text-[11px] font-semibold uppercase tracking-wider text-[#687588]">
              Pending Verification ({unverifiedQueue.length})
            </p>
            {unverifiedQueue.length === 0 ? (
              <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-5 text-center">
                <CheckCircle2 className="mx-auto h-7 w-7 text-[#22c58b]" />
                <p className="mt-2 text-xs font-medium text-[#f3f5f7]">Verify Queue is clear!</p>
                <p className="mt-1 text-[11px] text-[#687588]">
                  Drop files above to auto-extract and verify new documents.
                </p>
              </div>
            ) : (
              <ul className="space-y-1.5">
                {unverifiedQueue.map((item) => {
                  const selected = activeDoc?.id === item.id
                  return (
                    <li key={item.id}>
                      <button
                        type="button"
                        onClick={() => setSelectedId(item.id)}
                        className={`flex w-full items-start gap-2.5 rounded-xl border p-2.5 text-left transition ${
                          selected
                            ? 'border-[#22c58b]/60 bg-[#22c58b]/10'
                            : 'border-[#1f2733] bg-[#11151b] hover:border-[#2d3848]'
                        }`}
                      >
                        <FileText className="mt-0.5 h-4 w-4 shrink-0 text-[#22c58b]" />
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-xs font-semibold text-[#f3f5f7]">
                            {item.title}
                          </p>
                          <p className="truncate text-[11px] text-[#687588]">
                            {item.owner} · {item.category}
                          </p>
                        </div>
                      </button>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>

          {/* Active Draft Verification Form */}
          <div className="overflow-y-auto p-5 md:col-span-8">
            {!activeDoc ? (
              <div className="flex h-full items-center justify-center py-10 text-xs text-[#687588]">
                Select or upload a document to verify its extracted facts.
              </div>
            ) : (
              <div className="space-y-4">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <p className="text-xs font-semibold text-[#22c58b]">
                      Auto-Extracted Draft ({activeDoc.extractionProvider})
                    </p>
                    <p className="text-[11px] text-[#687588]">{activeDoc.filename}</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleVerify()}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#22c58b] px-4 py-2 text-xs font-semibold text-[#06130e] hover:bg-[#1eb37d]"
                  >
                    <CheckCircle2 className="h-4 w-4" />
                    Verify & Index
                  </button>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="sm:col-span-2">
                    <label
                      htmlFor="verify-title"
                      className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                    >
                      Title
                    </label>
                    <input
                      id="verify-title"
                      type="text"
                      value={title}
                      onChange={(e) => setTitle(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-3 py-1.5 text-sm text-[#f3f5f7] focus:border-[#22c58b] focus:outline-none"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="verify-owner"
                      className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                    >
                      Owner
                    </label>
                    <select
                      id="verify-owner"
                      value={
                        (DOCUMENT_OWNER_PRESETS as readonly string[]).includes(owner)
                          ? owner
                          : DOCUMENT_OWNER_PRESETS[0]
                      }
                      onChange={(e) => setOwner(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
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
                      htmlFor="verify-category"
                      className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                    >
                      Category
                    </label>
                    <select
                      id="verify-category"
                      value={
                        (DOCUMENT_CATEGORY_PRESETS as readonly string[]).includes(category)
                          ? category
                          : 'Other'
                      }
                      onChange={(e) => setCategory(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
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
                      htmlFor="verify-tax-year"
                      className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                    >
                      Tax / Validity Year
                    </label>
                    <input
                      id="verify-tax-year"
                      type="text"
                      value={taxYear}
                      onChange={(e) => setTaxYear(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="verify-expiry"
                      className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                    >
                      Expiry Date
                    </label>
                    <input
                      id="verify-expiry"
                      type="date"
                      value={expiryDate}
                      onChange={(e) => setExpiryDate(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="verify-sensitivity"
                      className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                    >
                      MCP Sensitivity
                    </label>
                    <select
                      id="verify-sensitivity"
                      value={sensitivity}
                      onChange={(e) => setSensitivity(e.target.value as DocumentSensitivity)}
                      className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                    >
                      <option value="mcp_readable">MCP: Full (default)</option>
                      <option value="mcp_masked">MCP: Masked (last-4)</option>
                      <option value="vault_only">Vault Only (metadata)</option>
                    </select>
                  </div>
                </div>

                {/* Extracted Facts */}
                <div>
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-semibold uppercase tracking-wider text-[#687588]">
                      Extracted Facts
                    </span>
                    <button
                      type="button"
                      onClick={() => setFactsJson((p) => [...p, { key: '', value: '' }])}
                      className="text-xs font-medium text-[#22c58b] hover:underline"
                    >
                      + Add Field
                    </button>
                  </div>
                  <div className="mt-1.5 space-y-1.5">
                    {factsJson.map((row, idx) => (
                      <div key={idx} className="flex gap-2">
                        <input
                          type="text"
                          value={row.key}
                          onChange={(e) =>
                            setFactsJson((prev) =>
                              prev.map((r, i) => (i === idx ? { ...r, key: e.target.value } : r)),
                            )
                          }
                          placeholder="key"
                          className="w-2/5 rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-1 font-mono text-xs text-[#98a4b5]"
                        />
                        <input
                          type="text"
                          value={row.value}
                          onChange={(e) =>
                            setFactsJson((prev) =>
                              prev.map((r, i) =>
                                i === idx ? { ...r, value: e.target.value } : r,
                              ),
                            )
                          }
                          placeholder="value"
                          className="flex-1 rounded-lg border border-[#243040] bg-[#11151b] px-2.5 py-1 font-mono text-xs text-[#f3f5f7]"
                        />
                      </div>
                    ))}
                  </div>
                </div>

                <div>
                  <label
                    htmlFor="verify-summary"
                    className="block text-[11px] font-semibold uppercase tracking-wider text-[#687588]"
                  >
                    Summary
                  </label>
                  <textarea
                    id="verify-summary"
                    rows={2}
                    value={summary}
                    onChange={(e) => setSummary(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-[#243040] bg-[#11151b] px-3 py-1.5 text-xs text-[#f3f5f7]"
                  />
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
