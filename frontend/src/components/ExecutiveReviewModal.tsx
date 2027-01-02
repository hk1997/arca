import { useState } from 'react'
import {
  AlertTriangle,
  BookmarkCheck,
  BookOpen,
  Compass,
  Copy,
  FileText,
  Sparkles,
  X,
} from 'lucide-react'
import { type ExecutiveReviewMemo } from '../data/mockData'

interface ExecutiveReviewModalProps {
  open: boolean
  reviews: ExecutiveReviewMemo[]
  onClose: () => void
  onGenerate: (opts: {
    quarter?: string
    saveToBrain?: boolean
  }) => Promise<ExecutiveReviewMemo | null>
}

function getCurrentQuarter(): string {
  const now = new Date()
  const q = Math.floor(now.getUTCMonth() / 3) + 1
  return `${now.getUTCFullYear()}-Q${q}`
}

function recentQuarterOptions(): string[] {
  const now = new Date()
  let year = now.getUTCFullYear()
  let q = Math.floor(now.getUTCMonth() / 3) + 1
  const out: string[] = []
  for (let i = 0; i < 4; i += 1) {
    out.push(`${year}-Q${q}`)
    q -= 1
    if (q < 1) {
      q = 4
      year -= 1
    }
  }
  return out
}

export function ExecutiveReviewModal({
  open,
  reviews,
  onClose,
  onGenerate,
}: ExecutiveReviewModalProps) {
  const [quarter, setQuarter] = useState<string>(getCurrentQuarter)
  const [activeReview, setActiveReview] = useState<ExecutiveReviewMemo | null>(null)
  const [generating, setGenerating] = useState(false)
  const [savingToBrain, setSavingToBrain] = useState(false)
  const [showMarkdown, setShowMarkdown] = useState(false)
  const [copied, setCopied] = useState(false)

  if (!open) return null

  const currentReview = activeReview ?? reviews[0] ?? null

  const handleGenerate = async (saveToBrain = false) => {
    if (generating || savingToBrain) return
    if (saveToBrain) {
      setSavingToBrain(true)
    } else {
      setGenerating(true)
    }
    try {
      const created = await onGenerate({ quarter, saveToBrain })
      if (created) setActiveReview(created)
    } finally {
      setGenerating(false)
      setSavingToBrain(false)
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="executive-review-title"
      data-testid="executive-review-modal"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs"
    >
      <div className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-[#1f2733] bg-[#11151b] shadow-2xl">
        {/* Header */}
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[#1f2733] p-4">
          <div>
            <p className="inline-flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-[#38bdf8]">
              <Compass className="h-3 w-3" />
              HBR Double-Loop Executive Review
            </p>
            <h2 id="executive-review-title" className="mt-0.5 text-base font-semibold text-[#f3f5f7]">
              Quarterly Strategic Synthesis
            </h2>
          </div>
          <div className="flex items-center gap-2">
            <select
              aria-label="Review Quarter"
              value={quarter}
              onChange={(e) => setQuarter(e.target.value)}
              className="rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
            >
              {recentQuarterOptions().map((qOpt) => (
                <option key={qOpt} value={qOpt}>
                  {qOpt}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => void handleGenerate(false)}
              disabled={generating || savingToBrain}
              className="inline-flex items-center gap-1 rounded-lg bg-[#22c58b] px-3 py-1.5 text-xs font-semibold text-[#06130e] hover:bg-[#1eb37d] disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {generating ? 'Synthesizing…' : 'Generate Memo'}
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close executive review"
              className="rounded-lg p-1.5 text-[#687588] hover:bg-[#171d26] hover:text-[#f3f5f7]"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-4 overflow-y-auto p-4">
          {!currentReview ? (
            <div className="rounded-xl border border-dashed border-[#2d3848] bg-[#090b0e] p-8 text-center">
              <BookOpen className="mx-auto h-7 w-7 text-[#38bdf8]" />
              <h3 className="mt-3 text-sm font-semibold text-[#f3f5f7]">
                Run Your {quarter} Double-Loop Review
              </h3>
              <p className="mx-auto mt-1 max-w-md text-xs text-[#687588]">
                Synthesizes live goal progress, Porter focus load, unwired lagging outcomes,
                repeatedly deferred milestones, and orphan Second Brain work into an executive memo
                questioning whether your current targets are still the right ones.
              </p>
              <button
                type="button"
                onClick={() => void handleGenerate(false)}
                disabled={generating}
                className="mt-4 inline-flex items-center gap-1.5 rounded-xl bg-[#22c58b] px-4 py-2 text-xs font-semibold text-[#06130e] hover:bg-[#1eb37d]"
              >
                <Sparkles className="h-3.5 w-3.5" />
                {generating ? 'Synthesizing…' : `Synthesize ${quarter} Memo`}
              </button>
            </div>
          ) : (
            <>
              {/* Top KPI Strip */}
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                <div className="rounded-xl border border-[#1f2733] bg-[#090b0e] p-3">
                  <p className="text-[10px] uppercase tracking-wider text-[#687588]">
                    Alignment Score
                  </p>
                  <p
                    className={`mt-1 text-lg font-bold tabular-nums ${
                      currentReview.alignmentScore >= 80
                        ? 'text-[#22c58b]'
                        : currentReview.alignmentScore >= 55
                          ? 'text-[#e5a54b]'
                          : 'text-[#f06464]'
                    }`}
                  >
                    {currentReview.alignmentScore}/100
                  </p>
                </div>
                <div className="rounded-xl border border-[#1f2733] bg-[#090b0e] p-3">
                  <p className="text-[10px] uppercase tracking-wider text-[#687588]">
                    Active Pillars
                  </p>
                  <p className="mt-1 text-lg font-bold tabular-nums text-[#f3f5f7]">
                    {currentReview.metrics.activePillarCount}/
                    {currentReview.metrics.activePillarCap}
                  </p>
                </div>
                <div className="rounded-xl border border-[#1f2733] bg-[#090b0e] p-3">
                  <p className="text-[10px] uppercase tracking-wider text-[#687588]">
                    Unwired Lagging
                  </p>
                  <p
                    className={`mt-1 text-lg font-bold tabular-nums ${
                      currentReview.metrics.unwiredLaggingCount > 0
                        ? 'text-[#e5a54b]'
                        : 'text-[#22c58b]'
                    }`}
                  >
                    {currentReview.metrics.unwiredLaggingCount}
                  </p>
                </div>
                <div className="rounded-xl border border-[#1f2733] bg-[#090b0e] p-3">
                  <p className="text-[10px] uppercase tracking-wider text-[#687588]">
                    Orphan Work
                  </p>
                  <p
                    className={`mt-1 text-lg font-bold tabular-nums ${
                      currentReview.metrics.orphanTodoCount > 0
                        ? 'text-[#e5a54b]'
                        : 'text-[#22c58b]'
                    }`}
                  >
                    {currentReview.metrics.orphanTodoCount}{' '}
                    <span className="text-xs font-normal text-[#687588]">
                      ({currentReview.metrics.orphanRatioPct}%)
                    </span>
                  </p>
                </div>
              </div>

              {/* Double-Loop Questions */}
              <div
                data-testid="double-loop-questions"
                className="rounded-xl border border-[#38bdf8]/35 bg-[#38bdf8]/8 p-3.5"
              >
                <p className="text-[11px] font-semibold uppercase tracking-wider text-[#38bdf8]">
                  Double-Loop Strategic Questions (&ldquo;Is this still the right target?&rdquo;)
                </p>
                <ol className="mt-2 list-decimal space-y-2 pl-4 text-xs leading-relaxed text-[#f3f5f7]">
                  {currentReview.doubleLoopQuestions.map((qText, i) => (
                    <li key={i}>{qText}</li>
                  ))}
                </ol>
              </div>

              {/* Flagged / Deferred Milestones */}
              {currentReview.flaggedMilestones.length > 0 && (
                <div
                  data-testid="flagged-milestones-section"
                  className="rounded-xl border border-[#e5a54b]/40 bg-[#e5a54b]/8 p-3.5"
                >
                  <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-[#e5a54b]">
                    <AlertTriangle className="h-3.5 w-3.5" />
                    Flagged, Stagnant &amp; Deferred Milestones (
                    {currentReview.flaggedMilestones.length})
                  </p>
                  <ul className="mt-2 space-y-1.5 text-xs">
                    {currentReview.flaggedMilestones.map((m) => (
                      <li
                        key={m.id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-[#090b0e]/80 px-2.5 py-2"
                      >
                        <span className="font-medium text-[#f3f5f7]">{m.title}</span>
                        <span className="text-[11px] text-[#e5a54b]">{m.reasons.join(' · ')}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Capacity Warnings */}
              {currentReview.capacityWarnings.length > 0 && (
                <div className="rounded-xl border border-[#f06464]/40 bg-[#f06464]/10 p-3.5">
                  <p className="text-[11px] font-semibold uppercase tracking-wider text-[#f06464]">
                    Over-Allocated Branches &amp; Capacity Warnings
                  </p>
                  <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-[#f3f5f7]">
                    {currentReview.capacityWarnings.map((w, idx) => (
                      <li key={idx}>{w}</li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Action Bar & Markdown Memo */}
              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setShowMarkdown((v) => !v)}
                    className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs font-medium text-[#98a4b5] hover:text-[#f3f5f7]"
                  >
                    <FileText className="h-3.5 w-3.5" />
                    {showMarkdown ? 'Hide Markdown Memo' : 'View Markdown Memo'}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      void navigator.clipboard?.writeText(currentReview.markdownMemo)
                      setCopied(true)
                      window.setTimeout(() => setCopied(false), 1800)
                    }}
                    className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs font-medium text-[#98a4b5] hover:text-[#f3f5f7]"
                  >
                    <Copy className="h-3.5 w-3.5" />
                    {copied ? 'Copied!' : 'Copy Memo'}
                  </button>
                </div>

                {currentReview.brainItemId ? (
                  <span
                    data-testid="review-saved-to-brain-badge"
                    className="inline-flex items-center gap-1 rounded-full bg-[#22c58b]/15 px-3 py-1 text-xs font-semibold text-[#22c58b]"
                  >
                    <BookmarkCheck className="h-3.5 w-3.5" />
                    Saved to Second Brain
                  </span>
                ) : (
                  <button
                    type="button"
                    disabled={savingToBrain}
                    onClick={() => void handleGenerate(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#38bdf8] px-3 py-1.5 text-xs font-semibold text-[#06130e] hover:opacity-90 disabled:opacity-50"
                  >
                    <BookmarkCheck className="h-3.5 w-3.5" />
                    {savingToBrain ? 'Saving…' : 'Save to Second Brain'}
                  </button>
                )}
              </div>

              {showMarkdown && (
                <pre
                  data-testid="executive-review-markdown"
                  className="max-h-64 overflow-auto whitespace-pre-wrap rounded-xl border border-[#1f2733] bg-[#090b0e] p-3 font-mono text-[11px] leading-relaxed text-[#98a4b5]"
                >
                  {currentReview.markdownMemo}
                </pre>
              )}

              {/* Past Reviews Switcher */}
              {reviews.length > 1 && (
                <div className="border-t border-[#1f2733] pt-3">
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-[#687588]">
                    Previous Reviews
                  </p>
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {reviews.map((rev) => (
                      <button
                        key={rev.id}
                        type="button"
                        onClick={() => setActiveReview(rev)}
                        className={`rounded-lg border px-2.5 py-1 text-[11px] transition ${
                          currentReview.id === rev.id
                            ? 'border-[#38bdf8] bg-[#38bdf8]/15 text-[#38bdf8]'
                            : 'border-[#1f2733] bg-[#090b0e] text-[#98a4b5] hover:text-[#f3f5f7]'
                        }`}
                      >
                        {rev.quarter} · {rev.alignmentScore}/100
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}
