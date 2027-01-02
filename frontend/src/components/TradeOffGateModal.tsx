import { useState, type FormEvent } from 'react'
import { AlertTriangle, ArrowRightLeft, ShieldAlert, X } from 'lucide-react'
import { type TradeOffGatePayload } from '../data/mockData'

interface TradeOffGateModalProps {
  open: boolean
  pendingTitle: string
  gate: TradeOffGatePayload | null
  submitting: boolean
  onCancel: () => void
  onConfirmSwap: (demotePillarId: string) => Promise<void>
  onConfirmOverride: (rationale: string) => Promise<void>
}

export function TradeOffGateModal({
  open,
  pendingTitle,
  gate,
  submitting,
  onCancel,
  onConfirmSwap,
  onConfirmOverride,
}: TradeOffGateModalProps) {
  const [resolutionMode, setResolutionMode] = useState<'swap' | 'override'>('swap')
  const [selectedDemoteId, setSelectedDemoteId] = useState<string>('')
  const [overrideRationale, setOverrideRationale] = useState('')

  if (!open || !gate) return null

  const activePillars = gate.activePillars
  const effectiveDemoteId =
    selectedDemoteId && activePillars.some((p) => p.id === selectedDemoteId)
      ? selectedDemoteId
      : (activePillars[0]?.id ?? '')

  const canSubmitSwap = resolutionMode === 'swap' && Boolean(effectiveDemoteId)
  const canSubmitOverride =
    resolutionMode === 'override' && overrideRationale.trim().length >= 5

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (submitting) return
    if (resolutionMode === 'swap' && effectiveDemoteId) {
      await onConfirmSwap(effectiveDemoteId)
    } else if (resolutionMode === 'override' && overrideRationale.trim().length >= 5) {
      await onConfirmOverride(overrideRationale.trim())
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="tradeoff-gate-title"
      data-testid="tradeoff-gate-modal"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs"
    >
      <div className="w-full max-w-md rounded-2xl border border-[#e5a54b]/50 bg-[#11151b] p-5 shadow-2xl">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-[#e5a54b]/40 bg-[#e5a54b]/15 text-[#e5a54b]">
              <ShieldAlert className="h-5 w-5" />
            </div>
            <div>
              <p className="text-[10px] font-semibold uppercase tracking-wider text-[#e5a54b]">
                Porter Strategic Trade-Off Gate ({gate.activePillarCount}/{gate.activePillarCap}{' '}
                Active)
              </p>
              <h2 id="tradeoff-gate-title" className="text-sm font-semibold text-[#f3f5f7]">
                Activating &ldquo;{pendingTitle}&rdquo;
              </h2>
            </div>
          </div>
          <button
            type="button"
            onClick={onCancel}
            aria-label="Close trade-off gate"
            className="rounded-lg p-1 text-[#687588] hover:bg-[#171d26] hover:text-[#f3f5f7]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <p className="mt-3 rounded-xl border border-[#e5a54b]/30 bg-[#e5a54b]/10 px-3 py-2.5 text-xs font-medium leading-relaxed text-[#f3f5f7]">
          {gate.message}
        </p>

        {/* Resolution Mode Tabs */}
        <div className="mt-4 grid grid-cols-2 gap-1.5 rounded-xl border border-[#1f2733] bg-[#090b0e] p-1 text-xs">
          <button
            type="button"
            onClick={() => setResolutionMode('swap')}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg py-1.5 font-semibold transition ${
              resolutionMode === 'swap'
                ? 'bg-[#22c58b] text-[#06130e]'
                : 'text-[#98a4b5] hover:text-[#f3f5f7]'
            }`}
          >
            <ArrowRightLeft className="h-3.5 w-3.5" />
            Move Branch to Maintenance
          </button>
          <button
            type="button"
            onClick={() => setResolutionMode('override')}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg py-1.5 font-semibold transition ${
              resolutionMode === 'override'
                ? 'bg-[#e5a54b] text-[#06130e]'
                : 'text-[#98a4b5] hover:text-[#f3f5f7]'
            }`}
          >
            <AlertTriangle className="h-3.5 w-3.5" />
            Explicit Override
          </button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-4 space-y-3">
          {resolutionMode === 'swap' ? (
            <div className="space-y-2">
              <p className="text-[11px] text-[#98a4b5]">
                Choose one active Primary Branch to shift into{' '}
                <strong className="text-[#f3f5f7]">Maintenance Mode</strong>:
              </p>
              <div className="space-y-1.5">
                {activePillars.map((pillar) => {
                  const checked = effectiveDemoteId === pillar.id
                  return (
                    <label
                      key={pillar.id}
                      className={`flex cursor-pointer items-center justify-between rounded-xl border px-3 py-2.5 text-xs transition ${
                        checked
                          ? 'border-[#22c58b] bg-[#22c58b]/10 text-[#f3f5f7]'
                          : 'border-[#1f2733] bg-[#090b0e] text-[#98a4b5] hover:border-[#2d3848]'
                      }`}
                    >
                      <span className="flex items-center gap-2 font-medium">
                        <input
                          type="radio"
                          name="demote-pillar"
                          value={pillar.id}
                          checked={checked}
                          onChange={() => setSelectedDemoteId(pillar.id)}
                          className="accent-[#22c58b]"
                        />
                        {pillar.title}
                      </span>
                      <span className="rounded-full bg-[#171d26] px-2 py-0.5 text-[10px] uppercase text-[#687588]">
                        Active → Maintenance
                      </span>
                    </label>
                  )
                })}
              </div>
            </div>
          ) : (
            <div className="space-y-2">
              <label
                htmlFor="tradeoff-override-rationale"
                className="block text-[11px] text-[#98a4b5]"
              >
                Log an explicit strategic rationale (minimum 5 characters) for exceeding 3 active
                branches:
              </label>
              <textarea
                id="tradeoff-override-rationale"
                rows={3}
                value={overrideRationale}
                onChange={(e) => setOverrideRationale(e.target.value)}
                placeholder="e.g. Time-boxed 30-day Q2 exam sprint before returning Craft to primary focus..."
                className="w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-xs text-[#f3f5f7] outline-none focus:border-[#e5a54b]"
              />
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onCancel}
              className="rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2 text-xs font-medium text-[#98a4b5] hover:text-[#f3f5f7]"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting || (resolutionMode === 'swap' ? !canSubmitSwap : !canSubmitOverride)}
              className={`rounded-xl px-4 py-2 text-xs font-semibold text-[#06130e] transition disabled:opacity-40 ${
                resolutionMode === 'swap'
                  ? 'bg-[#22c58b] hover:bg-[#1eb37d]'
                  : 'bg-[#e5a54b] hover:opacity-90'
              }`}
            >
              {submitting
                ? 'Applying…'
                : resolutionMode === 'swap'
                  ? 'Swap & Activate Branch'
                  : 'Log Override & Activate'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
