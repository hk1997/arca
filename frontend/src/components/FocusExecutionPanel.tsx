import { useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertTriangle,
  Brain,
  CheckCircle2,
  Clock,
  Coffee,
  Eye,
  Pause,
  Play,
  RotateCcw,
  Sparkles,
  Square,
  X,
} from 'lucide-react'
import { type FocusSprintStatus, type GoalMapNode } from '../data/mockData'
import { type FocusSprintResult, useArca } from '../state/arcaStore'

const DURATION_PRESETS = [25, 45, 60, 90] as const
const NSDR_BREAK_MINUTES = 20

function formatSeconds(totalSeconds: number): string {
  const clamped = Math.max(0, Math.floor(totalSeconds))
  const mins = Math.floor(clamped / 60)
  const secs = clamped % 60
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
}

interface FocusExecutionPanelProps {
  node: GoalMapNode
  parentMilestone?: GoalMapNode | null
  onExitFocus?: () => void
}

export function FocusExecutionPanel({
  node,
  parentMilestone,
  onExitFocus,
}: FocusExecutionPanelProps) {
  const { focusSprints, logFocusSprint } = useArca()

  const [plannedMinutes, setPlannedMinutes] = useState<number>(90)
  const [remainingSeconds, setRemainingSeconds] = useState<number>(90 * 60)
  const [running, setRunning] = useState<boolean>(false)
  const [startedAtIso, setStartedAtIso] = useState<string | null>(null)
  const endTimestampRef = useRef<number | null>(null)

  // Break prompt & 20m NSDR recovery timer
  const [showBreakPrompt, setShowBreakPrompt] = useState<boolean>(false)
  const [breakRunning, setBreakRunning] = useState<boolean>(false)
  const [breakRemainingSeconds, setBreakRemainingSeconds] = useState<number>(
    NSDR_BREAK_MINUTES * 60,
  )
  const breakEndRef = useRef<number | null>(null)

  // Dopamine RPE calibration form state
  const [showLogForm, setShowLogForm] = useState<boolean>(false)
  const [logStatus, setLogStatus] = useState<FocusSprintStatus>('completed')
  const [actualMinutes, setActualMinutes] = useState<string>('90')
  const [effortRpe, setEffortRpe] = useState<number | null>(null)
  const [frictionNote, setFrictionNote] = useState<string>('')
  const [markLeafDone, setMarkLeafDone] = useState<boolean>(false)
  const [submitting, setSubmitting] = useState<boolean>(false)
  const [lastResult, setLastResult] = useState<FocusSprintResult | null>(null)

  // Reset sprint timer cleanly when switching to a different Leaf Node
  const prevNodeIdRef = useRef<string>(node.id)
  useEffect(() => {
    if (prevNodeIdRef.current !== node.id) {
      prevNodeIdRef.current = node.id
      setRunning(false)
      endTimestampRef.current = null
      setStartedAtIso(null)
      setPlannedMinutes(90)
      setRemainingSeconds(90 * 60)
      setShowLogForm(false)
      setShowBreakPrompt(false)
      setBreakRunning(false)
      breakEndRef.current = null
      setLastResult(null)
      setEffortRpe(null)
      setFrictionNote('')
      setMarkLeafDone(false)
    }
  }, [node.id])

  // Wall-clock accurate countdown for ultradian sprint timer
  useEffect(() => {
    if (!running) return
    const tick = () => {
      if (endTimestampRef.current === null) return
      const diffSec = Math.ceil((endTimestampRef.current - Date.now()) / 1000)
      if (diffSec <= 0) {
        setRemainingSeconds(0)
        setRunning(false)
        endTimestampRef.current = null
        setLogStatus('completed')
        setActualMinutes(String(plannedMinutes))
        setShowLogForm(true)
        setShowBreakPrompt(true)
      } else {
        setRemainingSeconds(diffSec)
      }
    }
    tick()
    const id = window.setInterval(tick, 500)
    return () => window.clearInterval(id)
  }, [running, plannedMinutes])

  // Wall-clock accurate countdown for 20-minute NSDR recovery break
  useEffect(() => {
    if (!breakRunning) return
    const tick = () => {
      if (breakEndRef.current === null) return
      const diffSec = Math.ceil((breakEndRef.current - Date.now()) / 1000)
      if (diffSec <= 0) {
        setBreakRemainingSeconds(0)
        setBreakRunning(false)
        breakEndRef.current = null
      } else {
        setBreakRemainingSeconds(diffSec)
      }
    }
    tick()
    const id = window.setInterval(tick, 500)
    return () => window.clearInterval(id)
  }, [breakRunning])

  const nodeSprints = useMemo(
    () => focusSprints.filter((s) => s.nodeId === node.id).slice(0, 4),
    [focusSprints, node.id],
  )

  const handleSelectDuration = (mins: number) => {
    const clamped = Math.max(5, Math.min(180, Math.round(mins)))
    setPlannedMinutes(clamped)
    if (!running) {
      setRemainingSeconds(clamped * 60)
      setActualMinutes(String(clamped))
    }
  }

  const handleStartOrResume = () => {
    const baseSeconds = remainingSeconds > 0 ? remainingSeconds : plannedMinutes * 60
    if (!startedAtIso) {
      setStartedAtIso(new Date().toISOString())
    }
    endTimestampRef.current = Date.now() + baseSeconds * 1000
    setRemainingSeconds(baseSeconds)
    setRunning(true)
    setShowBreakPrompt(false)
  }

  const handlePause = () => {
    if (endTimestampRef.current !== null) {
      const left = Math.max(0, Math.ceil((endTimestampRef.current - Date.now()) / 1000))
      setRemainingSeconds(left)
    }
    endTimestampRef.current = null
    setRunning(false)
  }

  const handleReset = () => {
    setRunning(false)
    endTimestampRef.current = null
    setStartedAtIso(null)
    setRemainingSeconds(plannedMinutes * 60)
  }

  const openCalibrationForm = (status: FocusSprintStatus) => {
    if (running) handlePause()
    const elapsedSec = Math.max(0, plannedMinutes * 60 - remainingSeconds)
    const computedMins = elapsedSec >= 60 ? Math.round(elapsedSec / 60) : plannedMinutes
    setLogStatus(status)
    setActualMinutes(String(Math.max(1, Math.min(240, computedMins))))
    setMarkLeafDone(status === 'completed' && node.status !== 'completed')
    setShowLogForm(true)
  }

  const handleSaveSprint = async () => {
    if (submitting) return
    const parsedMins = Number(actualMinutes)
    const safeMins = Number.isFinite(parsedMins) ? Math.max(1, Math.min(240, Math.round(parsedMins))) : plannedMinutes
    setSubmitting(true)
    try {
      const res = await logFocusSprint({
        nodeId: node.id,
        durationMinutes: safeMins,
        plannedMinutes,
        startedAt: startedAtIso ?? undefined,
        completedAt: new Date().toISOString(),
        status: logStatus,
        effortRpe,
        frictionNote: frictionNote.trim(),
        markLeafDone: logStatus === 'completed' && markLeafDone,
      })
      if (res) {
        setLastResult(res)
        setShowLogForm(false)
        setEffortRpe(null)
        setFrictionNote('')
        setStartedAtIso(null)
        setRemainingSeconds(plannedMinutes * 60)
        if (logStatus === 'completed') {
          setShowBreakPrompt(true)
        }
      }
    } finally {
      setSubmitting(false)
    }
  }

  const startNsdrBreak = () => {
    setBreakRemainingSeconds(NSDR_BREAK_MINUTES * 60)
    breakEndRef.current = Date.now() + NSDR_BREAK_MINUTES * 60 * 1000
    setBreakRunning(true)
  }

  const totalPlannedSec = Math.max(1, plannedMinutes * 60)
  const pctElapsed = Math.min(100, Math.max(0, ((totalPlannedSec - remainingSeconds) / totalPlannedSec) * 100))
  const ringRadius = 46
  const ringCirc = 2 * Math.PI * ringRadius
  const ringOffset = ringCirc - (pctElapsed / 100) * ringCirc

  const showParentRecoveryReminder =
    parentMilestone &&
    (parentMilestone.health === 'amber' || parentMilestone.health === 'red') &&
    Boolean(parentMilestone.recoveryRule?.trim())

  return (
    <div
      data-testid="focus-execution-panel"
      className="space-y-3 rounded-xl border border-[#22c58b]/35 bg-[#090b0e] p-3"
    >
      {/* Foveal Focus Header */}
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <span className="inline-flex h-6 w-6 items-center justify-center rounded-lg bg-[#22c58b]/15 text-[#22c58b]">
            <Eye className="h-3.5 w-3.5" />
          </span>
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wider text-[#22c58b]">
              Foveal Focus Mode
            </p>
            <p className="text-[10px] text-[#687588]">
              Ultradian Sprint ·{' '}
              <span className="capitalize text-[#98a4b5]">
                {node.frictionLevel ?? 'medium'} friction
              </span>
            </p>
          </div>
        </div>
        {onExitFocus && (
          <button
            type="button"
            onClick={onExitFocus}
            aria-label="Exit Foveal Focus Mode"
            className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1 text-[10px] font-medium text-[#98a4b5] hover:border-[#2d3848] hover:text-[#f3f5f7]"
          >
            <X className="h-3 w-3" />
            Exit Focus
          </button>
        )}
      </div>

      {/* Parent Milestone Recovery Rule reminder if parent is Amber/Red */}
      {showParentRecoveryReminder && parentMilestone && (
        <div className="rounded-lg border border-[#e5a54b]/35 bg-[#e5a54b]/10 p-2 text-[11px]">
          <p className="flex items-center gap-1 font-semibold text-[#e5a54b]">
            <AlertTriangle className="h-3 w-3 shrink-0" />
            Milestone Recovery Rule ({parentMilestone.title})
          </p>
          <p className="mt-0.5 text-[#f3f5f7]">{parentMilestone.recoveryRule}</p>
        </div>
      )}

      {/* 90-Minute Ultradian Sprint Timer */}
      <div className="flex flex-col items-center rounded-xl border border-[#1f2733] bg-[#11151b] p-3">
        <div className="relative flex items-center justify-center">
          <svg width={112} height={112} className="-rotate-90" aria-hidden="true">
            <circle
              cx={56}
              cy={56}
              r={ringRadius}
              fill="none"
              stroke="#1f2733"
              strokeWidth={6}
            />
            <circle
              cx={56}
              cy={56}
              r={ringRadius}
              fill="none"
              stroke={running ? '#22c58b' : '#38bdf8'}
              strokeWidth={6}
              strokeLinecap="round"
              strokeDasharray={ringCirc}
              strokeDashoffset={ringOffset}
            />
          </svg>
          <div className="absolute flex flex-col items-center">
            <span
              data-testid="ultradian-timer-display"
              className="text-xl font-bold tabular-nums tracking-tight text-[#f3f5f7]"
            >
              {formatSeconds(remainingSeconds)}
            </span>
            <span className="text-[10px] text-[#687588]">
              {running ? 'Deep Bout Active' : `${plannedMinutes}m Ultradian`}
            </span>
          </div>
        </div>

        {/* Duration Presets + Custom Input */}
        <div className="mt-3 flex flex-wrap items-center justify-center gap-1.5">
          {DURATION_PRESETS.map((mins) => (
            <button
              key={mins}
              type="button"
              disabled={running}
              onClick={() => handleSelectDuration(mins)}
              className={`rounded-md px-2 py-1 text-[11px] font-medium tabular-nums transition ${
                plannedMinutes === mins
                  ? 'bg-[#22c58b]/20 text-[#22c58b] ring-1 ring-[#22c58b]/50'
                  : 'border border-[#1f2733] bg-[#090b0e] text-[#98a4b5] hover:text-[#f3f5f7]'
              } disabled:opacity-45`}
            >
              {mins}m
            </button>
          ))}
          <label className="inline-flex items-center gap-1 rounded-md border border-[#1f2733] bg-[#090b0e] px-1.5 py-0.5 text-[10px] text-[#687588]">
            <span>Custom</span>
            <input
              type="number"
              aria-label="Custom sprint minutes"
              min={5}
              max={180}
              disabled={running}
              value={plannedMinutes}
              onChange={(e) => {
                const v = Number(e.target.value)
                if (Number.isFinite(v) && v >= 5 && v <= 180) handleSelectDuration(v)
              }}
              className="w-10 bg-transparent text-right text-[11px] tabular-nums text-[#f3f5f7] outline-none"
            />
          </label>
        </div>

        {/* Timer Controls */}
        <div className="mt-3 flex w-full flex-wrap items-center justify-center gap-1.5">
          {!running ? (
            <button
              type="button"
              onClick={handleStartOrResume}
              className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-[#22c58b] px-3 py-1.5 text-xs font-semibold text-[#06130e] transition hover:bg-[#1eb37d]"
            >
              <Play className="h-3.5 w-3.5" />
              {remainingSeconds < plannedMinutes * 60 ? 'Resume Sprint' : 'Start Sprint'}
            </button>
          ) : (
            <button
              type="button"
              onClick={handlePause}
              className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-[#e5a54b] px-3 py-1.5 text-xs font-semibold text-[#06130e] transition hover:opacity-90"
            >
              <Pause className="h-3.5 w-3.5" />
              Pause
            </button>
          )}
          <button
            type="button"
            onClick={() => openCalibrationForm('completed')}
            className="inline-flex items-center gap-1 rounded-lg border border-[#22c58b]/45 bg-[#22c58b]/10 px-2.5 py-1.5 text-xs font-medium text-[#22c58b] hover:bg-[#22c58b]/20"
          >
            <CheckCircle2 className="h-3.5 w-3.5" />
            Complete Sprint
          </button>
          <button
            type="button"
            onClick={() => openCalibrationForm('aborted')}
            aria-label="Abort sprint early"
            title="Log aborted sprint"
            className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-2 py-1.5 text-xs text-[#98a4b5] hover:border-[#f06464]/45 hover:text-[#f06464]"
          >
            <Square className="h-3 w-3" />
          </button>
          <button
            type="button"
            onClick={handleReset}
            aria-label="Reset sprint timer"
            title="Reset timer"
            className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-2 py-1.5 text-xs text-[#98a4b5] hover:text-[#f3f5f7]"
          >
            <RotateCcw className="h-3 w-3" />
          </button>
        </div>
      </div>

      {/* 20-Minute NSDR / Physical Recovery Break Prompt */}
      {showBreakPrompt && (
        <div
          data-testid="nsdr-break-prompt"
          className="rounded-xl border border-[#38bdf8]/40 bg-[#38bdf8]/10 p-2.5 text-xs"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 font-semibold text-[#38bdf8]">
              <Coffee className="h-3.5 w-3.5" />
              20m NSDR / Defocus Recovery Break
            </span>
            <button
              type="button"
              onClick={() => {
                setShowBreakPrompt(false)
                setBreakRunning(false)
              }}
              aria-label="Dismiss break prompt"
              className="text-[#98a4b5] hover:text-[#f3f5f7]"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          <p className="mt-1 text-[11px] text-[#98a4b5]">
            Step away from screens, relax into panoramic vision, or run a 20-minute NSDR protocol to
            replenish acetylcholine &amp; catecholamines before your next bout.
          </p>
          <div className="mt-2 flex items-center justify-between">
            {breakRunning ? (
              <span className="font-mono text-xs font-semibold tabular-nums text-[#38bdf8]">
                Recovery remaining: {formatSeconds(breakRemainingSeconds)}
              </span>
            ) : (
              <button
                type="button"
                onClick={startNsdrBreak}
                className="rounded-lg bg-[#38bdf8]/20 px-2.5 py-1 text-[11px] font-semibold text-[#38bdf8] hover:bg-[#38bdf8]/30"
              >
                Start 20m Recovery Break
              </button>
            )}
          </div>
        </div>
      )}

      {/* Dopamine RPE Calibration Form */}
      {showLogForm && (
        <div
          data-testid="rpe-calibration-form"
          className="space-y-2.5 rounded-xl border border-[#2d3848] bg-[#11151b] p-3 text-xs"
        >
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-1.5 font-semibold text-[#f3f5f7]">
              <Brain className="h-3.5 w-3.5 text-[#a855f7]" />
              Dopamine RPE &amp; Friction Calibration
            </span>
            <button
              type="button"
              onClick={() => setShowLogForm(false)}
              aria-label="Close sprint log form"
              className="text-[#687588] hover:text-[#f3f5f7]"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div>
              <label htmlFor="focus-actual-mins" className="block text-[10px] text-[#98a4b5]">
                Actual Minutes
              </label>
              <input
                id="focus-actual-mins"
                type="number"
                min={1}
                max={240}
                value={actualMinutes}
                onChange={(e) => setActualMinutes(e.target.value)}
                className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2 py-1 text-xs tabular-nums text-[#f3f5f7]"
              />
            </div>
            <div>
              <label htmlFor="focus-status" className="block text-[10px] text-[#98a4b5]">
                Outcome
              </label>
              <select
                id="focus-status"
                value={logStatus}
                onChange={(e) => setLogStatus(e.target.value as FocusSprintStatus)}
                className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2 py-1 text-xs text-[#f3f5f7]"
              >
                <option value="completed">Completed</option>
                <option value="aborted">Aborted Early</option>
              </select>
            </div>
          </div>

          {/* Effort / Friction RPE 1-10 */}
          <div>
            <div className="flex items-center justify-between text-[10px] text-[#98a4b5]">
              <span>Friction / Effort RPE (optional, 1–10)</span>
              <span className="tabular-nums text-[#f3f5f7]">
                {effortRpe !== null ? `RPE ${effortRpe}/10` : 'Unrated'}
              </span>
            </div>
            <div className="mt-1.5 grid grid-cols-10 gap-1">
              {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((score) => (
                <button
                  key={score}
                  type="button"
                  aria-label={`Effort RPE ${score}`}
                  aria-pressed={effortRpe === score}
                  onClick={() => setEffortRpe(effortRpe === score ? null : score)}
                  className={`rounded-md py-1 text-[10px] font-semibold tabular-nums transition ${
                    effortRpe === score
                      ? score >= 7
                        ? 'bg-[#a855f7] text-white'
                        : 'bg-[#22c58b] text-[#06130e]'
                      : 'border border-[#1f2733] bg-[#090b0e] text-[#98a4b5] hover:border-[#2d3848]'
                  }`}
                >
                  {score}
                </button>
              ))}
            </div>
          </div>

          {/* Friction Overcome Note */}
          <div>
            <label htmlFor="focus-friction-note" className="block text-[10px] text-[#98a4b5]">
              Friction Overcome Note
            </label>
            <textarea
              id="focus-friction-note"
              rows={2}
              value={frictionNote}
              onChange={(e) => setFrictionNote(e.target.value)}
              placeholder="e.g. Low energy at start, pushed past the 10-min resistance wall..."
              className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#a855f7]"
            />
          </div>

          {logStatus === 'completed' && (
            <label className="flex items-center gap-2 text-[11px] text-[#98a4b5]">
              <input
                type="checkbox"
                checked={markLeafDone}
                onChange={(e) => setMarkLeafDone(e.target.checked)}
                className="h-3.5 w-3.5 accent-[#22c58b]"
              />
              Mark this action node complete
            </label>
          )}

          <button
            type="button"
            disabled={submitting}
            onClick={() => void handleSaveSprint()}
            className="w-full rounded-lg bg-[#22c58b] py-1.5 text-xs font-semibold text-[#06130e] transition hover:bg-[#1eb37d] disabled:opacity-50"
          >
            {submitting ? 'Saving Sprint…' : 'Save Focus Sprint'}
          </button>
        </div>
      )}

      {/* Intermittent Dopamine RPE Reinforcement Cue (rendered ONLY when triggered) */}
      {lastResult && (
        lastResult.reinforcement.triggered && lastResult.reinforcement.message ? (
          <div
            data-testid="dopamine-rpe-cue"
            className="rounded-xl border border-[#a855f7]/45 bg-[#a855f7]/12 p-2.5 text-xs"
          >
            <p className="flex items-center gap-1.5 font-semibold text-[#c084fc]">
              <Sparkles className="h-3.5 w-3.5 shrink-0" />
              Effort-Anchored Reinforcement
            </p>
            <p className="mt-1 leading-relaxed text-[#f3f5f7]">
              {lastResult.reinforcement.message}
            </p>
          </div>
        ) : (
          <div
            data-testid="sprint-logged-neutral"
            className="rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-2 text-[11px] text-[#98a4b5]"
          >
            Logged {lastResult.sprint.durationMinutes}m sprint ({lastResult.sprint.status}) to
            ultradian telemetry.
          </div>
        )
      )}

      {/* Recent Sprints on this Leaf Node */}
      {nodeSprints.length > 0 && (
        <div className="space-y-1.5 border-t border-[#1f2733] pt-2.5">
          <p className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-[#687588]">
            <Clock className="h-3 w-3" />
            Recent Sprints on Action ({nodeSprints.length})
          </p>
          {nodeSprints.map((sp) => (
            <div
              key={sp.id}
              className="rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-[11px]"
            >
              <div className="flex items-center justify-between gap-2 tabular-nums">
                <span className="font-medium text-[#f3f5f7]">
                  {sp.durationMinutes}m ·{' '}
                  <span className={sp.status === 'completed' ? 'text-[#22c58b]' : 'text-[#e5a54b]'}>
                    {sp.status}
                  </span>
                </span>
                <span className="text-[10px] text-[#687588]">
                  {sp.effortRpe !== null ? `RPE ${sp.effortRpe}/10 · ` : ''}
                  {sp.date}
                </span>
              </div>
              {sp.frictionNote && (
                <p className="mt-0.5 text-[10px] text-[#98a4b5]">{sp.frictionNote}</p>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
