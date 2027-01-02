import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import {
  type AccountItem,
  type AccountTransaction,
  type AutomationJob,
  type BrainItem,
  type BrainItemType,
  type BrainStatus,
  type BrainVisibility,
  type BrainWorkoutStats,
  type CategoryRule,
  type CommodityPriceMap,
  type CommodityType,
  type CurrencyCode,
  type DailyUltradianLoad,
  DEFAULT_COMMODITY_PRICES,
  type DocumentFactValue,
  type DocumentItem,
  type DocumentLifecycle,
  type DocumentSensitivity,
  EMPTY_WORKOUT_STATS,
  type ExecutiveReviewMemo,
  type ExpenseItem,
  type FinancialGoal,
  type FocusReinforcement,
  type FocusSprint,
  type FocusSprintStatus,
  type FocusTelemetry,
  type GoalAlignmentAudit,
  type GoalBindingKind,
  type GoalBindingMetric,
  type GoalFrictionLevel,
  type GoalHealthStatus,
  type GoalIndicatorType,
  type GoalLinkedSource,
  type GoalMapGraph,
  type GoalMapLens,
  type GoalMapNode,
  type GoalNodeBinding,
  type GoalNodeStatus,
  type GoalNodeTelemetry,
  type GoalNodeTier,
  type GoalPillarState,
  INITIAL_ACCOUNT_TXNS,
  INITIAL_ACCOUNTS,
  INITIAL_AUTOMATIONS,
  INITIAL_BRAIN_ITEMS,
  INITIAL_DOCUMENTS,
  INITIAL_EXPENSES,
  INITIAL_FOCUS_SPRINTS,
  INITIAL_GOAL_MAP_NODES,
  INITIAL_GOALS,
  INITIAL_HOLDINGS,
  INITIAL_RULES,
  type OrphanResolveAction,
  type OrphanTodoItem,
  type PillarAllocationSummary,
  type TradeOffAuditEntry,
  type TradeOffGatePayload,
  type UltradianLoadStatus,
  type UnwiredLaggingMilestone,
  type WeeklyOrphanSweep,
  type MonthlyBudget,
  type MonthlyDigest,
  type NetWorthPoint,
  PORTFOLIOS,
  type PortfolioHolding,
  type PortfolioSummary,
  type StoredGoalMapNode,
  type TabId,
  type ViewScope,
  computeDocumentLifecycle,
  convertCurrency,
  formatMoney,
  formatRelativeFreshness,
  getCommodityUnitPrice,
  setLiveFxRates,
} from '../data/mockData'
import { ApiError, apiFetch, apiUploadCsv, apiUploadDocument } from '../lib/api'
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
  valueGbp: number
  costInCurrency: number
  pnlInCurrency: number
  pnlPct: number
}

export type QuickAddMode = 'expense' | 'transfer' | 'goal' | 'todo' | 'workout' | 'memory'
export type BrainSubTab =
  | 'all'
  | 'todo'
  | 'workout'
  | 'memory'
  | 'goal_map'
  | 'trackers'
  | 'vault'

export class TradeOffGateError extends Error {
  gate: TradeOffGatePayload
  constructor(gate: TradeOffGatePayload) {
    super(gate.message)
    this.name = 'TradeOffGateError'
    this.gate = gate
  }
}

function parseTradeOffGateError(err: unknown): TradeOffGateError | null {
  if (err instanceof TradeOffGateError) return err
  if (!(err instanceof ApiError) || err.status !== 409) return null
  const body = err.body as Record<string, unknown> | undefined
  const detail =
    body && typeof body.detail === 'object' && body.detail !== null
      ? (body.detail as Record<string, unknown>)
      : body
  if (!detail || detail.code !== 'TRADE_OFF_GATE_REQUIRED') return null
  const rawPillars = Array.isArray(detail.active_pillars)
    ? (detail.active_pillars as Array<Record<string, unknown>>)
    : []
  return new TradeOffGateError({
    code: 'TRADE_OFF_GATE_REQUIRED',
    message:
      typeof detail.message === 'string'
        ? detail.message
        : 'Capacity is fixed. Which existing branch moves to maintenance mode to fund this one?',
    activePillarCap: Number(detail.active_pillar_cap ?? 3),
    activePillarCount: Number(detail.active_pillar_count ?? rawPillars.length),
    activePillars: rawPillars.map((p) => ({
      id: String(p.id ?? ''),
      title: String(p.title ?? ''),
      visibility: p.visibility === 'household' ? 'household' : 'solo',
    })),
  })
}

export interface GoalNodeUpsertInput {
  id?: string
  tier: GoalNodeTier
  parentId?: string | null
  title: string
  description?: string
  status?: GoalNodeStatus
  visibility?: BrainVisibility
  dueDate?: string | null
  sortOrder?: number
  color?: string | null
  binding?: GoalNodeBinding | null
  likelyFailurePoint?: string
  recoveryRule?: string
  frictionLevel?: GoalFrictionLevel
  scheduledDate?: string | null
  estimatedSprints?: number
  pillarState?: GoalPillarState
  indicatorType?: GoalIndicatorType
  demotePillarId?: string | null
  overrideRationale?: string | null
}

export interface GoalNodePatchInput {
  tier?: GoalNodeTier
  parentId?: string | null
  title?: string
  description?: string
  status?: GoalNodeStatus
  visibility?: BrainVisibility
  dueDate?: string | null
  sortOrder?: number
  color?: string | null
  binding?: GoalNodeBinding | null
  likelyFailurePoint?: string
  recoveryRule?: string
  frictionLevel?: GoalFrictionLevel
  scheduledDate?: string | null
  estimatedSprints?: number
  pillarState?: GoalPillarState
  indicatorType?: GoalIndicatorType
  demotePillarId?: string | null
  overrideRationale?: string | null
}

export interface FocusSprintInput {
  nodeId: string
  durationMinutes: number
  plannedMinutes?: number
  date?: string
  startedAt?: string
  completedAt?: string
  status?: FocusSprintStatus
  effortRpe?: number | null
  frictionNote?: string
  markLeafDone?: boolean
}

export interface FocusSprintResult {
  sprint: FocusSprint
  reinforcement: FocusReinforcement
  dailyLoad: DailyUltradianLoad
}

interface RawGoalNodeBinding {
  kind: GoalBindingKind
  entity_id?: string | null
  exercise_name?: string | null
  metric?: GoalBindingMetric | null
  target_value?: number | null
  currency?: CurrencyCode
  todo_tag?: string | null
}

interface RawGoalNodeTelemetry {
  source?: 'binding' | 'rollup' | 'manual' | 'none'
  resolved?: boolean
  binding_kind?: GoalBindingKind | null
  entity_id?: string | null
  entity_label?: string | null
  metric?: string | null
  current_value?: number | null
  target_value?: number | null
  unit?: string | null
  progress_pct?: number | null
  display_value?: string
  is_completed?: boolean
  vision_excerpt?: string | null
  warning?: string | null
}

interface RawGoalMapNode {
  id: string
  owner_id?: string
  visibility?: BrainVisibility
  tier: GoalNodeTier
  parent_id?: string | null
  title: string
  description?: string
  status?: GoalNodeStatus
  pillar_state?: GoalPillarState
  indicator_type?: GoalIndicatorType
  deferral_count?: number
  last_progress_at?: string | null
  override_rationale?: string | null
  due_date?: string | null
  sort_order?: number
  color?: string | null
  binding?: RawGoalNodeBinding | null
  likely_failure_point?: string
  recovery_rule?: string
  friction_level?: GoalFrictionLevel
  scheduled_date?: string | null
  estimated_sprints?: number
  telemetry?: RawGoalNodeTelemetry
  health?: GoalHealthStatus
  child_count?: number
  created_at?: string
  updated_at?: string
}

interface RawFocusSprint {
  id: string
  owner_id?: string
  visibility?: BrainVisibility
  node_id: string
  node_title?: string
  parent_milestone_id?: string | null
  date: string
  started_at?: string
  completed_at?: string
  planned_minutes?: number
  duration_minutes: number
  status?: FocusSprintStatus
  friction_level?: GoalFrictionLevel
  effort_rpe?: number | null
  friction_note?: string
  reinforcement_triggered?: boolean
  reinforcement_cue_type?: string | null
  reinforcement_message?: string | null
  created_at?: string
}

interface RawDailyUltradianLoad {
  date: string
  completed_sprints?: number
  focus_minutes?: number
  scheduled_high_friction_leaves?: number
  remaining_scheduled_bouts?: number
  deep_cognitive_bouts?: number
  brain_workouts?: number
  total_load_bouts?: number
  load_status?: UltradianLoadStatus
  nudge?: string | null
  scheduled_nodes?: Array<{
    id: string
    title: string
    estimated_sprints?: number
    remaining_sprints?: number
  }>
}

interface RawFocusTelemetryResponse {
  scope?: ViewScope
  window_days?: number
  target_date?: string
  summary?: {
    total_sprints?: number
    completed_sprints?: number
    aborted_sprints?: number
    completion_rate_pct?: number
    total_focus_minutes?: number
    avg_sprint_minutes?: number
    avg_effort_rpe?: number | null
    reinforcements_triggered?: number
    workouts_in_window?: number
  }
  target_day_load?: RawDailyUltradianLoad
  peak_hours?: Array<{ hour: number; label: string; count: number; avg_rpe?: number | null }>
  friction_logs?: Array<{
    sprint_id: string
    node_id: string
    node_title: string
    date: string
    duration_minutes: number
    status?: FocusSprintStatus
    effort_rpe?: number | null
    friction_note?: string
    reinforcement_triggered?: boolean
  }>
  daily_load?: RawDailyUltradianLoad[]
  overloaded_days?: RawDailyUltradianLoad[]
  recovery_nudge?: string | null
  computed_at?: string
}

function emptyDailyLoad(date: string): DailyUltradianLoad {
  return {
    date,
    completedSprints: 0,
    focusMinutes: 0,
    scheduledHighFrictionLeaves: 0,
    remainingScheduledBouts: 0,
    deepCognitiveBouts: 0,
    brainWorkouts: 0,
    totalLoadBouts: 0,
    loadStatus: 'optimal',
    nudge: null,
    scheduledNodes: [],
  }
}

function emptyFocusTelemetry(scope: ViewScope): FocusTelemetry {
  const todayIso = new Date().toISOString().slice(0, 10)
  const targetDay = emptyDailyLoad(todayIso)
  return {
    scope,
    windowDays: 14,
    targetDate: todayIso,
    summary: {
      totalSprints: 0,
      completedSprints: 0,
      abortedSprints: 0,
      completionRatePct: 0,
      totalFocusMinutes: 0,
      avgSprintMinutes: 0,
      avgEffortRpe: null,
      reinforcementsTriggered: 0,
      workoutsInWindow: 0,
    },
    targetDayLoad: targetDay,
    peakHours: [],
    frictionLogs: [],
    dailyLoad: [targetDay],
    overloadedDays: [],
    recoveryNudge: null,
    computedAt: new Date().toISOString(),
  }
}

function mapRawDailyLoad(raw?: RawDailyUltradianLoad | null, fallbackDate?: string): DailyUltradianLoad {
  const d = raw?.date || fallbackDate || new Date().toISOString().slice(0, 10)
  if (!raw) return emptyDailyLoad(d)
  return {
    date: d,
    completedSprints: Number(raw.completed_sprints ?? 0),
    focusMinutes: Number(raw.focus_minutes ?? 0),
    scheduledHighFrictionLeaves: Number(raw.scheduled_high_friction_leaves ?? 0),
    remainingScheduledBouts: Number(raw.remaining_scheduled_bouts ?? 0),
    deepCognitiveBouts: Number(raw.deep_cognitive_bouts ?? 0),
    brainWorkouts: Number(raw.brain_workouts ?? 0),
    totalLoadBouts: Number(raw.total_load_bouts ?? 0),
    loadStatus: raw.load_status || 'optimal',
    nudge: raw.nudge ?? null,
    scheduledNodes: Array.isArray(raw.scheduled_nodes)
      ? raw.scheduled_nodes.map((n) => ({
          id: n.id,
          title: n.title,
          estimatedSprints: Number(n.estimated_sprints ?? 1),
          remainingSprints: Number(n.remaining_sprints ?? 0),
        }))
      : [],
  }
}

function mapRawFocusSprint(raw: RawFocusSprint): FocusSprint {
  return {
    id: raw.id,
    ownerId: raw.owner_id,
    visibility: raw.visibility === 'household' ? 'household' : 'solo',
    nodeId: raw.node_id,
    nodeTitle: raw.node_title || '',
    parentMilestoneId: raw.parent_milestone_id ?? null,
    date: raw.date,
    startedAt: raw.started_at,
    completedAt: raw.completed_at,
    plannedMinutes: Number(raw.planned_minutes ?? 90),
    durationMinutes: Number(raw.duration_minutes ?? 0),
    status: raw.status === 'aborted' ? 'aborted' : 'completed',
    frictionLevel: raw.friction_level || 'medium',
    effortRpe: typeof raw.effort_rpe === 'number' ? raw.effort_rpe : null,
    frictionNote: raw.friction_note || '',
    reinforcementTriggered: Boolean(raw.reinforcement_triggered),
    reinforcementCueType: raw.reinforcement_cue_type ?? null,
    reinforcementMessage: raw.reinforcement_message ?? null,
    createdAt: raw.created_at,
  }
}

function mapRawFocusTelemetry(raw: RawFocusTelemetryResponse, fallbackScope: ViewScope): FocusTelemetry {
  const targetDate = raw.target_date || new Date().toISOString().slice(0, 10)
  const s = raw.summary ?? {}
  return {
    scope: raw.scope || fallbackScope,
    windowDays: Number(raw.window_days ?? 14),
    targetDate,
    summary: {
      totalSprints: Number(s.total_sprints ?? 0),
      completedSprints: Number(s.completed_sprints ?? 0),
      abortedSprints: Number(s.aborted_sprints ?? 0),
      completionRatePct: Number(s.completion_rate_pct ?? 0),
      totalFocusMinutes: Number(s.total_focus_minutes ?? 0),
      avgSprintMinutes: Number(s.avg_sprint_minutes ?? 0),
      avgEffortRpe: typeof s.avg_effort_rpe === 'number' ? s.avg_effort_rpe : null,
      reinforcementsTriggered: Number(s.reinforcements_triggered ?? 0),
      workoutsInWindow: Number(s.workouts_in_window ?? 0),
    },
    targetDayLoad: mapRawDailyLoad(raw.target_day_load, targetDate),
    peakHours: Array.isArray(raw.peak_hours)
      ? raw.peak_hours.map((p) => ({
          hour: Number(p.hour),
          label: p.label,
          count: Number(p.count),
          avgRpe: typeof p.avg_rpe === 'number' ? p.avg_rpe : null,
        }))
      : [],
    frictionLogs: Array.isArray(raw.friction_logs)
      ? raw.friction_logs.map((f) => ({
          sprintId: f.sprint_id,
          nodeId: f.node_id,
          nodeTitle: f.node_title,
          date: f.date,
          durationMinutes: Number(f.duration_minutes),
          status: f.status === 'aborted' ? 'aborted' : 'completed',
          effortRpe: typeof f.effort_rpe === 'number' ? f.effort_rpe : null,
          frictionNote: f.friction_note || '',
          reinforcementTriggered: Boolean(f.reinforcement_triggered),
        }))
      : [],
    dailyLoad: Array.isArray(raw.daily_load)
      ? raw.daily_load.map((d) => mapRawDailyLoad(d, targetDate))
      : [mapRawDailyLoad(raw.target_day_load, targetDate)],
    overloadedDays: Array.isArray(raw.overloaded_days)
      ? raw.overloaded_days.map((d) => mapRawDailyLoad(d, targetDate))
      : [],
    recoveryNudge: raw.recovery_nudge ?? null,
    computedAt: raw.computed_at || new Date().toISOString(),
  }
}

function evaluateDemoReinforcement(params: {
  sprintId: string
  status: FocusSprintStatus
  effortRpe: number | null
  frictionNote: string
  milestoneCompleted: boolean
}): FocusReinforcement {
  if (params.status !== 'completed') {
    return { triggered: false, cueType: null, message: null }
  }
  let hash = 2166136261
  const key = `arca-rpe:${params.sprintId}`
  for (let i = 0; i < key.length; i += 1) {
    hash ^= key.charCodeAt(i)
    hash = Math.imul(hash, 16777619)
  }
  const roll = (hash >>> 0) / 4294967296
  let threshold = 0.35
  if (params.effortRpe !== null && params.effortRpe >= 7) threshold += 0.2
  if (params.frictionNote.trim()) threshold += 0.05
  if (params.milestoneCompleted) threshold = Math.max(threshold, 0.7)
  if (roll >= threshold) {
    return { triggered: false, cueType: null, message: null }
  }
  if (params.milestoneCompleted) {
    return {
      triggered: true,
      cueType: 'milestone_breakthrough',
      message:
        'Milestone completed through deliberate friction. Notice the effort itself—that is where neuroplasticity locks in.',
    }
  }
  if (params.effortRpe !== null && params.effortRpe >= 7) {
    return {
      triggered: true,
      cueType: 'friction_mastery',
      message:
        'High-friction sprint completed despite resistance. Staying engaged during cognitive strain drives dopaminergic adaptation.',
    }
  }
  return {
    triggered: true,
    cueType: 'deep_focus_pulse',
    message:
      'Clean ultradian focus bout logged. Step away from screens for 15–20 minutes (NSDR or optic flow walk) to consolidate memory.',
  }
}

function computeDemoFocusTelemetry(params: {
  sprints: FocusSprint[]
  nodes: StoredGoalMapNode[]
  brainItems: BrainItem[]
  scope: ViewScope
}): FocusTelemetry {
  const todayIso = new Date().toISOString().slice(0, 10)
  const dayMs = 86_400_000
  const startIso = new Date(Date.parse(todayIso) - 13 * dayMs).toISOString().slice(0, 10)

  const windowSprints = params.sprints
    .filter((s) => s.date >= startIso && s.date <= todayIso)
    .sort((a, b) => `${b.date}${b.completedAt ?? ''}`.localeCompare(`${a.date}${a.completedAt ?? ''}`))

  const windowWorkouts = params.brainItems.filter(
    (b) =>
      b.type === 'workout' &&
      b.status !== 'archived' &&
      Boolean(b.date) &&
      (b.date as string).slice(0, 10) >= startIso &&
      (b.date as string).slice(0, 10) <= todayIso,
  )

  const sprintsByDay = new Map<string, FocusSprint[]>()
  for (const s of windowSprints) {
    const list = sprintsByDay.get(s.date) ?? []
    list.push(s)
    sprintsByDay.set(s.date, list)
  }

  const workoutsByDay = new Map<string, BrainItem[]>()
  for (const w of windowWorkouts) {
    const d = (w.date as string).slice(0, 10)
    const list = workoutsByDay.get(d) ?? []
    list.push(w)
    workoutsByDay.set(d, list)
  }

  const daySet = new Set<string>([todayIso])
  for (const d of sprintsByDay.keys()) daySet.add(d)
  for (const d of workoutsByDay.keys()) daySet.add(d)
  for (const n of params.nodes) {
    if (
      n.tier === 'leaf' &&
      n.status === 'active' &&
      n.frictionLevel === 'high' &&
      n.scheduledDate &&
      n.scheduledDate >= startIso &&
      n.scheduledDate <= todayIso
    ) {
      daySet.add(n.scheduledDate)
    }
  }

  const dailyLoad: DailyUltradianLoad[] = [...daySet]
    .sort((a, b) => b.localeCompare(a))
    .map((dayIso) => {
      const daySprints = sprintsByDay.get(dayIso) ?? []
      const completed = daySprints.filter((s) => s.status === 'completed')
      const focusMinutes = daySprints.reduce((acc, s) => acc + s.durationMinutes, 0)
      const byNode = new Map<string, number>()
      for (const s of completed) {
        byNode.set(s.nodeId, (byNode.get(s.nodeId) ?? 0) + 1)
      }

      const scheduledNodes: DailyUltradianLoad['scheduledNodes'] = []
      let remainingScheduledBouts = 0
      for (const n of params.nodes) {
        if (
          n.tier === 'leaf' &&
          n.status === 'active' &&
          n.frictionLevel === 'high' &&
          n.scheduledDate === dayIso
        ) {
          const est = Math.max(1, n.estimatedSprints ?? 1)
          const done = byNode.get(n.id) ?? 0
          const rem = Math.max(0, est - done)
          remainingScheduledBouts += rem
          scheduledNodes.push({
            id: n.id,
            title: n.title,
            estimatedSprints: est,
            remainingSprints: rem,
          })
        }
      }

      const deepCognitiveBouts = completed.length + remainingScheduledBouts
      const brainWorkouts = (workoutsByDay.get(dayIso) ?? []).length
      const totalLoadBouts = deepCognitiveBouts + brainWorkouts
      let loadStatus: UltradianLoadStatus = 'optimal'
      let nudge: string | null = null
      if (deepCognitiveBouts > 3 || (deepCognitiveBouts >= 3 && brainWorkouts >= 1)) {
        loadStatus = 'overloaded'
        nudge = `Ultradian overload risk on ${dayIso}: ${deepCognitiveBouts} deep cognitive bouts${brainWorkouts ? ` + ${brainWorkouts} workout(s)` : ''}. Defer extra high-friction work, switch to low-friction admin tasks, or take a 20-minute NSDR / walk.`
      } else if (deepCognitiveBouts === 3 || (deepCognitiveBouts === 2 && brainWorkouts >= 1)) {
        loadStatus = 'caution'
        nudge = `Approaching daily biological limit on ${dayIso}: ${deepCognitiveBouts} deep cognitive bouts${brainWorkouts ? ` + ${brainWorkouts} workout(s)` : ''}. Protect recovery with a 20-minute NSDR break before adding another intense block.`
      }

      return {
        date: dayIso,
        completedSprints: completed.length,
        focusMinutes,
        scheduledHighFrictionLeaves: scheduledNodes.length,
        remainingScheduledBouts,
        deepCognitiveBouts,
        brainWorkouts,
        totalLoadBouts,
        loadStatus,
        nudge,
        scheduledNodes,
      }
    })

  const targetDayLoad = dailyLoad.find((d) => d.date === todayIso) ?? emptyDailyLoad(todayIso)
  const overloadedDays = dailyLoad.filter((d) => d.loadStatus !== 'optimal')
  const completedList = windowSprints.filter((s) => s.status === 'completed')
  const totalFocusMinutes = windowSprints.reduce((acc, s) => acc + s.durationMinutes, 0)
  const rpes = windowSprints.map((s) => s.effortRpe).filter((v): v is number => v !== null)
  const avgEffortRpe =
    rpes.length > 0 ? Math.round((rpes.reduce((a, b) => a + b, 0) / rpes.length) * 100) / 100 : null

  return {
    scope: params.scope,
    windowDays: 14,
    targetDate: todayIso,
    summary: {
      totalSprints: windowSprints.length,
      completedSprints: completedList.length,
      abortedSprints: windowSprints.length - completedList.length,
      completionRatePct:
        windowSprints.length > 0
          ? Math.round((completedList.length / windowSprints.length) * 1000) / 10
          : 0,
      totalFocusMinutes,
      avgSprintMinutes:
        windowSprints.length > 0
          ? Math.round((totalFocusMinutes / windowSprints.length) * 10) / 10
          : 0,
      avgEffortRpe,
      reinforcementsTriggered: windowSprints.filter((s) => s.reinforcementTriggered).length,
      workoutsInWindow: windowWorkouts.length,
    },
    targetDayLoad,
    peakHours: [],
    frictionLogs: windowSprints
      .filter((s) => s.frictionNote.trim().length > 0 || s.effortRpe !== null)
      .slice(0, 25)
      .map((s) => ({
        sprintId: s.id,
        nodeId: s.nodeId,
        nodeTitle: s.nodeTitle,
        date: s.date,
        durationMinutes: s.durationMinutes,
        status: s.status,
        effortRpe: s.effortRpe,
        frictionNote: s.frictionNote,
        reinforcementTriggered: s.reinforcementTriggered,
      })),
    dailyLoad,
    overloadedDays,
    recoveryNudge: targetDayLoad.nudge ?? overloadedDays[0]?.nudge ?? null,
    computedAt: new Date().toISOString(),
  }
}

interface RawGoalMapResponse {
  scope?: ViewScope
  currency?: CurrencyCode
  lens?: GoalMapLens
  available_lenses?: GoalMapLens[]
  nodes?: RawGoalMapNode[]
  edges?: Array<{ id: string; source: string; target: string }>
  summary?: {
    total_nodes?: number
    counts_by_tier?: Record<GoalNodeTier, number>
    pillar_health_counts?: Record<GoalHealthStatus, number>
    overall_progress_pct?: number
    completed_leaves?: number
    total_leaves?: number
  }
  computed_at?: string
}

function emptyGoalMapGraph(
  scope: ViewScope,
  currency: CurrencyCode,
  lens: GoalMapLens = 'telemetry',
): GoalMapGraph {
  return {
    scope,
    currency,
    lens,
    availableLenses: ['telemetry', 'focus', 'alignment'],
    nodes: [],
    edges: [],
    summary: {
      totalNodes: 0,
      countsByTier: { core: 0, pillar: 0, milestone: 0, leaf: 0 },
      pillarHealthCounts: { green: 0, amber: 0, red: 0, neutral: 0 },
      overallProgressPct: 0,
      completedLeaves: 0,
      totalLeaves: 0,
    },
    computedAt: new Date().toISOString(),
  }
}

function mapRawGoalBinding(raw?: RawGoalNodeBinding | null): GoalNodeBinding | null {
  if (!raw || !raw.kind) return null
  return {
    kind: raw.kind,
    entityId: raw.entity_id ?? null,
    exerciseName: raw.exercise_name ?? null,
    metric: raw.metric ?? null,
    targetValue: raw.target_value ?? null,
    currency: raw.currency ?? 'GBP',
    todoTag: raw.todo_tag ?? null,
  }
}

function serializeGoalBinding(binding?: GoalNodeBinding | null): Record<string, unknown> | null {
  if (!binding) return null
  const out: Record<string, unknown> = {
    kind: binding.kind,
    currency: binding.currency ?? 'GBP',
  }
  if (binding.entityId) out.entity_id = binding.entityId
  if (binding.exerciseName) out.exercise_name = binding.exerciseName
  if (binding.metric) out.metric = binding.metric
  if (typeof binding.targetValue === 'number' && Number.isFinite(binding.targetValue)) {
    out.target_value = binding.targetValue
  }
  if (binding.todoTag) out.todo_tag = binding.todoTag
  return out
}

function mapRawGoalNode(raw: RawGoalMapNode): GoalMapNode {
  const tel = raw.telemetry ?? {}
  return {
    id: raw.id,
    ownerId: raw.owner_id,
    visibility: raw.visibility === 'household' ? 'household' : 'solo',
    tier: raw.tier || 'leaf',
    parentId: raw.parent_id ?? null,
    title: raw.title || '',
    description: raw.description || '',
    status: raw.status || 'active',
    pillarState: raw.pillar_state || (raw.status === 'archived' ? 'archived' : 'active'),
    indicatorType:
      raw.indicator_type ||
      (raw.tier === 'leaf'
        ? 'leading'
        : raw.tier === 'milestone'
          ? 'lagging'
          : 'unclassified'),
    deferralCount: Number(raw.deferral_count ?? 0),
    lastProgressAt: raw.last_progress_at ?? null,
    overrideRationale: raw.override_rationale ?? null,
    dueDate: raw.due_date ?? null,
    sortOrder: Number(raw.sort_order ?? 0),
    color: raw.color ?? null,
    binding: mapRawGoalBinding(raw.binding),
    likelyFailurePoint: raw.likely_failure_point || '',
    recoveryRule: raw.recovery_rule || '',
    frictionLevel: raw.friction_level || 'medium',
    scheduledDate: raw.scheduled_date ?? null,
    estimatedSprints: Number(raw.estimated_sprints ?? 1),
    telemetry: {
      source: tel.source || 'none',
      resolved: tel.resolved !== false,
      bindingKind: tel.binding_kind ?? null,
      entityId: tel.entity_id ?? null,
      entityLabel: tel.entity_label ?? null,
      metric: tel.metric ?? null,
      currentValue: tel.current_value ?? null,
      targetValue: tel.target_value ?? null,
      unit: tel.unit ?? null,
      progressPct: typeof tel.progress_pct === 'number' ? tel.progress_pct : null,
      displayValue: tel.display_value || '',
      isCompleted: Boolean(tel.is_completed),
      visionExcerpt: tel.vision_excerpt ?? null,
      warning: tel.warning ?? null,
    },
    health: raw.health || 'neutral',
    childCount: Number(raw.child_count ?? 0),
    createdAt: raw.created_at,
    updatedAt: raw.updated_at,
  }
}

function mapRawGoalMapGraph(
  raw: RawGoalMapResponse,
  fallbackScope: ViewScope,
  fallbackCurrency: CurrencyCode,
  fallbackLens: GoalMapLens,
): GoalMapGraph {
  const nodes = Array.isArray(raw.nodes) ? raw.nodes.map(mapRawGoalNode) : []
  const edges = Array.isArray(raw.edges) ? raw.edges : []
  const s = raw.summary ?? {}
  return {
    scope: raw.scope || fallbackScope,
    currency: raw.currency || fallbackCurrency,
    lens: raw.lens || fallbackLens,
    availableLenses:
      Array.isArray(raw.available_lenses) && raw.available_lenses.length > 0
        ? raw.available_lenses
        : ['telemetry', 'focus', 'alignment'],
    nodes,
    edges,
    summary: {
      totalNodes: Number(s.total_nodes ?? nodes.length),
      countsByTier: s.counts_by_tier ?? { core: 0, pillar: 0, milestone: 0, leaf: 0 },
      pillarHealthCounts: s.pillar_health_counts ?? { green: 0, amber: 0, red: 0, neutral: 0 },
      overallProgressPct: Number(s.overall_progress_pct ?? 0),
      completedLeaves: Number(s.completed_leaves ?? 0),
      totalLeaves: Number(s.total_leaves ?? 0),
      activePillarCount: Number(
        (s as Record<string, unknown>).active_pillar_count ??
          nodes.filter(
            (n) =>
              n.tier === 'pillar' &&
              n.status !== 'archived' &&
              (n.pillarState ?? 'active') === 'active',
          ).length,
      ),
      activePillarCap: Number((s as Record<string, unknown>).active_pillar_cap ?? 3),
      maintenancePillarCount: Number(
        (s as Record<string, unknown>).maintenance_pillar_count ??
          nodes.filter(
            (n) =>
              n.tier === 'pillar' &&
              n.status !== 'archived' &&
              n.pillarState === 'maintenance',
          ).length,
      ),
    },
    computedAt: raw.computed_at || new Date().toISOString(),
  }
}

const ACTIVE_PILLAR_CAP = 3
const PORTER_GATE_PROMPT =
  'Capacity is fixed. Which existing branch moves to maintenance mode to fund this one?'

function effectivePillarState(node: {
  status?: GoalNodeStatus
  pillarState?: GoalPillarState
}): GoalPillarState {
  if (node.status === 'archived') return 'archived'
  if (node.pillarState === 'active' || node.pillarState === 'maintenance' || node.pillarState === 'archived') {
    return node.pillarState
  }
  if (node.status === 'paused') return 'maintenance'
  return 'active'
}

function effectiveIndicatorType(node: {
  tier: GoalNodeTier
  indicatorType?: GoalIndicatorType
  binding?: GoalNodeBinding | null
}): GoalIndicatorType {
  if (node.indicatorType === 'lagging' || node.indicatorType === 'leading' || node.indicatorType === 'unclassified') {
    return node.indicatorType
  }
  if (node.tier === 'leaf') return 'leading'
  if (node.tier === 'milestone') {
    const k = node.binding?.kind
    if (k === 'workout_metric' || k === 'brain_todo') return 'leading'
    return 'lagging'
  }
  return 'unclassified'
}

function emptyAlignmentAudit(scope: ViewScope, currency: CurrencyCode): GoalAlignmentAudit {
  return {
    scope,
    currency,
    alignmentScore: 100,
    branchAllocation: {
      activePillarCap: ACTIVE_PILLAR_CAP,
      activeCount: 0,
      maintenanceCount: 0,
      archivedCount: 0,
      overCap: false,
      activePillars: [],
      maintenancePillars: [],
      archivedPillars: [],
      overallocatedPillars: [],
      capacityWarnings: [],
    },
    indicatorAudit: {
      wiredLaggingCount: 0,
      unwiredLaggingCount: 0,
      leadingMilestoneCount: 0,
      unwiredLaggingMilestones: [],
    },
    orphanWork: {
      openTodosCount: 0,
      linkedTodosCount: 0,
      orphanCount: 0,
      orphanRatioPct: 0,
      orphanTodos: [],
      latestWeeklySweep: null,
    },
    tradeOffHistory: [],
    computedAt: new Date().toISOString(),
  }
}

function mapRawPillarSummary(raw: Record<string, unknown>): PillarAllocationSummary {
  return {
    id: String(raw.id ?? ''),
    title: String(raw.title ?? ''),
    pillarState: (raw.pillar_state as GoalPillarState) || 'active',
    health: (raw.health as GoalHealthStatus) || 'neutral',
    progressPct: typeof raw.progress_pct === 'number' ? raw.progress_pct : null,
    activeMilestones: Number(raw.active_milestones ?? 0),
    activeLeaves: Number(raw.active_leaves ?? 0),
    openLinkedTodos: Number(raw.open_linked_todos ?? 0),
    overallocated: Boolean(raw.overallocated),
    warnings: Array.isArray(raw.warnings) ? raw.warnings.map(String) : [],
    overrideRationale: typeof raw.override_rationale === 'string' ? raw.override_rationale : null,
  }
}

function mapRawAlignmentAudit(
  raw: Record<string, unknown>,
  fallbackScope: ViewScope,
  fallbackCurrency: CurrencyCode,
): GoalAlignmentAudit {
  const ba = (raw.branch_allocation as Record<string, unknown>) ?? {}
  const ia = (raw.indicator_audit as Record<string, unknown>) ?? {}
  const ow = (raw.orphan_work as Record<string, unknown>) ?? {}
  const rawSweep = ow.latest_weekly_sweep as Record<string, unknown> | null | undefined

  return {
    scope: (raw.scope as ViewScope) || fallbackScope,
    currency: (raw.currency as CurrencyCode) || fallbackCurrency,
    alignmentScore: Number(raw.alignment_score ?? 100),
    branchAllocation: {
      activePillarCap: Number(ba.active_pillar_cap ?? ACTIVE_PILLAR_CAP),
      activeCount: Number(ba.active_count ?? 0),
      maintenanceCount: Number(ba.maintenance_count ?? 0),
      archivedCount: Number(ba.archived_count ?? 0),
      overCap: Boolean(ba.over_cap),
      activePillars: Array.isArray(ba.active_pillars)
        ? ba.active_pillars.map((p) => mapRawPillarSummary(p as Record<string, unknown>))
        : [],
      maintenancePillars: Array.isArray(ba.maintenance_pillars)
        ? ba.maintenance_pillars.map((p) => mapRawPillarSummary(p as Record<string, unknown>))
        : [],
      archivedPillars: Array.isArray(ba.archived_pillars)
        ? ba.archived_pillars.map((p) => {
            const r = p as Record<string, unknown>
            return {
              id: String(r.id ?? ''),
              title: String(r.title ?? ''),
              pillarState: 'archived' as const,
              health: (r.health as GoalHealthStatus) || 'neutral',
              progressPct: typeof r.progress_pct === 'number' ? r.progress_pct : null,
            }
          })
        : [],
      overallocatedPillars: Array.isArray(ba.overallocated_pillars)
        ? ba.overallocated_pillars.map((p) => mapRawPillarSummary(p as Record<string, unknown>))
        : [],
      capacityWarnings: Array.isArray(ba.capacity_warnings)
        ? ba.capacity_warnings.map(String)
        : [],
    },
    indicatorAudit: {
      wiredLaggingCount: Number(ia.wired_lagging_count ?? 0),
      unwiredLaggingCount: Number(ia.unwired_lagging_count ?? 0),
      leadingMilestoneCount: Number(ia.leading_milestone_count ?? 0),
      unwiredLaggingMilestones: Array.isArray(ia.unwired_lagging_milestones)
        ? ia.unwired_lagging_milestones.map((m) => {
            const r = m as Record<string, unknown>
            return {
              id: String(r.id ?? ''),
              title: String(r.title ?? ''),
              parentId: r.parent_id ? String(r.parent_id) : null,
              pillarId: r.pillar_id ? String(r.pillar_id) : null,
              pillarTitle: r.pillar_title ? String(r.pillar_title) : null,
              indicatorType: (r.indicator_type as GoalIndicatorType) || 'lagging',
              health: (r.health as GoalHealthStatus) || 'neutral',
              progressPct: typeof r.progress_pct === 'number' ? r.progress_pct : null,
              dueDate: r.due_date ? String(r.due_date) : null,
              reason: String(r.reason ?? ''),
            }
          })
        : [],
    },
    orphanWork: {
      openTodosCount: Number(ow.open_todos_count ?? 0),
      linkedTodosCount: Number(ow.linked_todos_count ?? 0),
      orphanCount: Number(ow.orphan_count ?? 0),
      orphanRatioPct: Number(ow.orphan_ratio_pct ?? 0),
      orphanTodos: Array.isArray(ow.orphan_todos)
        ? ow.orphan_todos.map((t) => {
            const r = t as Record<string, unknown>
            return {
              id: String(r.id ?? ''),
              title: String(r.title ?? ''),
              content: String(r.content ?? ''),
              date: r.date ? String(r.date) : null,
              isOverdue: Boolean(r.is_overdue),
              priority: (r.priority as 'low' | 'medium' | 'high') || 'medium',
              tags: Array.isArray(r.tags) ? r.tags.map(String) : [],
              visibility: r.visibility === 'household' ? 'household' : 'solo',
              deferralCount: Number(r.deferral_count ?? 0),
            }
          })
        : [],
      latestWeeklySweep: rawSweep
        ? {
            sweptAt: String(rawSweep.swept_at ?? ''),
            openTodosCount: Number(rawSweep.open_todos_count ?? 0),
            linkedTodosCount: Number(rawSweep.linked_todos_count ?? 0),
            orphanCount: Number(rawSweep.orphan_count ?? 0),
            orphanRatioPct: Number(rawSweep.orphan_ratio_pct ?? 0),
            orphanIds: Array.isArray(rawSweep.orphan_ids) ? rawSweep.orphan_ids.map(String) : [],
          }
        : null,
    },
    tradeOffHistory: Array.isArray(raw.trade_off_history)
      ? raw.trade_off_history.map((t) => {
          const r = t as Record<string, unknown>
          return {
            id: String(r.id ?? ''),
            actorId: r.actor_id ? String(r.actor_id) : undefined,
            action:
              r.action === 'explicit_override' ? 'explicit_override' : 'swap_to_maintenance',
            activatedPillarId: String(r.activated_pillar_id ?? ''),
            activatedPillarTitle: String(r.activated_pillar_title ?? ''),
            demotedPillarId: r.demoted_pillar_id ? String(r.demoted_pillar_id) : null,
            demotedPillarTitle: r.demoted_pillar_title ? String(r.demoted_pillar_title) : null,
            rationale: String(r.rationale ?? ''),
            activeCountAfter: Number(r.active_count_after ?? 0),
            createdAt: String(r.created_at ?? ''),
          }
        })
      : [],
    computedAt: String(raw.computed_at ?? new Date().toISOString()),
  }
}

function mapRawExecutiveReview(raw: Record<string, unknown>): ExecutiveReviewMemo {
  const m = (raw.metrics as Record<string, unknown>) ?? {}
  return {
    id: String(raw.id ?? ''),
    quarter: String(raw.quarter ?? ''),
    scope: (raw.scope as ViewScope) || 'household',
    currency: (raw.currency as CurrencyCode) || 'GBP',
    alignmentScore: Number(raw.alignment_score ?? 0),
    metrics: {
      overallProgressPct: Number(m.overall_progress_pct ?? 0),
      alignmentScore: Number(m.alignment_score ?? raw.alignment_score ?? 0),
      activePillarCount: Number(m.active_pillar_count ?? 0),
      activePillarCap: Number(m.active_pillar_cap ?? ACTIVE_PILLAR_CAP),
      maintenancePillarCount: Number(m.maintenance_pillar_count ?? 0),
      overallocatedPillarCount: Number(m.overallocated_pillar_count ?? 0),
      porterOverridesCount: Number(m.porter_overrides_count ?? 0),
      unwiredLaggingCount: Number(m.unwired_lagging_count ?? 0),
      orphanTodoCount: Number(m.orphan_todo_count ?? 0),
      orphanRatioPct: Number(m.orphan_ratio_pct ?? 0),
      flaggedMilestonesCount: Number(m.flagged_milestones_count ?? 0),
      flaggedTodosCount: Number(m.flagged_todos_count ?? 0),
      focusSprints90d: Number(m.focus_sprints_90d ?? 0),
      focusHours90d: Number(m.focus_hours_90d ?? 0),
      workouts30d: Number(m.workouts_30d ?? 0),
    },
    flaggedMilestones: Array.isArray(raw.flagged_milestones)
      ? raw.flagged_milestones.map((item) => {
          const r = item as Record<string, unknown>
          return {
            id: String(r.id ?? ''),
            title: String(r.title ?? ''),
            pillarTitle: r.pillar_title ? String(r.pillar_title) : null,
            status: (r.status as GoalNodeStatus) || 'active',
            health: (r.health as GoalHealthStatus) || 'neutral',
            progressPct: typeof r.progress_pct === 'number' ? r.progress_pct : null,
            dueDate: r.due_date ? String(r.due_date) : null,
            deferralCount: Number(r.deferral_count ?? 0),
            reasons: Array.isArray(r.reasons) ? r.reasons.map(String) : [],
          }
        })
      : [],
    flaggedTodos: Array.isArray(raw.flagged_todos)
      ? raw.flagged_todos.map((item) => {
          const r = item as Record<string, unknown>
          return {
            id: String(r.id ?? ''),
            title: String(r.title ?? ''),
            date: r.date ? String(r.date) : null,
            deferralCount: Number(r.deferral_count ?? 0),
            reasons: Array.isArray(r.reasons) ? r.reasons.map(String) : [],
          }
        })
      : [],
    overallocatedPillars: Array.isArray(raw.overallocated_pillars)
      ? raw.overallocated_pillars.map((p) => mapRawPillarSummary(p as Record<string, unknown>))
      : [],
    capacityWarnings: Array.isArray(raw.capacity_warnings)
      ? raw.capacity_warnings.map(String)
      : [],
    doubleLoopQuestions: Array.isArray(raw.double_loop_questions)
      ? raw.double_loop_questions.map(String)
      : [],
    markdownMemo: String(raw.markdown_memo ?? ''),
    brainItemId: raw.brain_item_id ? String(raw.brain_item_id) : null,
    createdAt: String(raw.created_at ?? new Date().toISOString()),
  }
}

function computeDemoAlignmentAudit(params: {
  graph: GoalMapGraph
  allRawNodes: StoredGoalMapNode[]
  brainItems: BrainItem[]
  tradeOffHistory: TradeOffAuditEntry[]
  latestSweep: WeeklyOrphanSweep | null
  scope: ViewScope
  currency: CurrencyCode
}): GoalAlignmentAudit {
  const todayIso = new Date().toISOString().slice(0, 10)
  const nodes = params.graph.nodes
  const nodesById = new Map(nodes.map((n) => [n.id, n]))
  const childrenByParent = new Map<string, GoalMapNode[]>()
  for (const n of nodes) {
    if (n.parentId) {
      const list = childrenByParent.get(n.parentId) ?? []
      list.push(n)
      childrenByParent.set(n.parentId, list)
    }
  }

  const openTodos = params.brainItems.filter((i) => i.type === 'todo' && i.status === 'open')
  const todoToNodes = new Map<string, Set<string>>(openTodos.map((t) => [t.id, new Set()]))
  const nodeToTodos = new Map<string, Set<string>>(nodes.map((n) => [n.id, new Set()]))

  for (const todo of openTodos) {
    const linkedNid =
      typeof todo.metadata?.goal_node_id === 'string' ? todo.metadata.goal_node_id.trim() : ''
    if (linkedNid && nodesById.has(linkedNid)) {
      todoToNodes.get(todo.id)?.add(linkedNid)
      nodeToTodos.get(linkedNid)?.add(todo.id)
    }
  }
  for (const node of nodes) {
    if (node.binding?.kind !== 'brain_todo') continue
    if (node.binding.entityId && todoToNodes.has(node.binding.entityId)) {
      todoToNodes.get(node.binding.entityId)?.add(node.id)
      nodeToTodos.get(node.id)?.add(node.binding.entityId)
    }
    if (node.binding.todoTag) {
      const tag = node.binding.todoTag.toLowerCase().replace(/^#/, '')
      for (const todo of openTodos) {
        if (todo.tags.includes(tag)) {
          todoToNodes.get(todo.id)?.add(node.id)
          nodeToTodos.get(node.id)?.add(todo.id)
        }
      }
    }
  }

  const subtreeIds = (rootId: string): Set<string> => {
    const out = new Set<string>([rootId])
    const q = [rootId]
    while (q.length > 0) {
      const curr = q.shift()!
      for (const child of childrenByParent.get(curr) ?? []) {
        if (!out.has(child.id)) {
          out.add(child.id)
          q.push(child.id)
        }
      }
    }
    return out
  }

  const ancestorPillar = (node: GoalMapNode): GoalMapNode | null => {
    let cursor: GoalMapNode | undefined = node
    const seen = new Set<string>()
    while (cursor && !seen.has(cursor.id)) {
      seen.add(cursor.id)
      if (cursor.tier === 'pillar') return cursor
      cursor = cursor.parentId ? nodesById.get(cursor.parentId) : undefined
    }
    return null
  }

  const activePillars: PillarAllocationSummary[] = []
  const maintenancePillars: PillarAllocationSummary[] = []
  const overallocatedPillars: PillarAllocationSummary[] = []
  const archivedPillars = params.allRawNodes
    .filter(
      (n) =>
        n.tier === 'pillar' &&
        (n.status === 'archived' || effectivePillarState(n) === 'archived'),
    )
    .map((n) => ({
      id: n.id,
      title: n.title,
      pillarState: 'archived' as const,
      health: 'neutral' as const,
      progressPct: null,
    }))

  for (const node of nodes) {
    if (node.tier !== 'pillar') continue
    const pstate = effectivePillarState(node)
    if (pstate === 'archived') continue
    const sub = subtreeIds(node.id)
    let activeMilestones = 0
    let activeLeaves = 0
    const linkedTodoIds = new Set<string>()
    for (const nid of sub) {
      const subNode = nodesById.get(nid)
      if (nid !== node.id && subNode) {
        if (subNode.tier === 'milestone' && subNode.status === 'active') activeMilestones += 1
        if (subNode.tier === 'leaf' && subNode.status === 'active') activeLeaves += 1
      }
      for (const tid of nodeToTodos.get(nid) ?? []) linkedTodoIds.add(tid)
    }
    const warnings: string[] = []
    if (activeMilestones > 4) warnings.push(`${activeMilestones} active milestones (recommended max 4)`)
    if (activeLeaves > 8) warnings.push(`${activeLeaves} active actions (recommended max 8)`)
    if (linkedTodoIds.size > 8) {
      warnings.push(`${linkedTodoIds.size} open linked todos (recommended max 8)`)
    }
    const summary: PillarAllocationSummary = {
      id: node.id,
      title: node.title,
      pillarState: pstate,
      health: node.health,
      progressPct: node.telemetry.progressPct,
      activeMilestones,
      activeLeaves,
      openLinkedTodos: linkedTodoIds.size,
      overallocated: warnings.length > 0,
      warnings,
      overrideRationale: node.overrideRationale ?? null,
    }
    if (pstate === 'maintenance') {
      maintenancePillars.push(summary)
    } else {
      activePillars.push(summary)
      if (summary.overallocated) overallocatedPillars.push(summary)
    }
  }

  const overCap = activePillars.length > ACTIVE_PILLAR_CAP
  const capacityWarnings: string[] = []
  if (overCap) {
    capacityWarnings.push(
      `${activePillars.length} active primary branches exceed Porter's ${ACTIVE_PILLAR_CAP}-branch focus cap. Move a branch to maintenance mode.`,
    )
  }
  for (const op of overallocatedPillars) {
    capacityWarnings.push(`'${op.title}' is over-allocated: ${op.warnings.join('; ')}.`)
  }

  const unwiredLaggingMilestones: UnwiredLaggingMilestone[] = []
  let wiredLaggingCount = 0
  let leadingMilestoneCount = 0
  for (const node of nodes) {
    if (node.tier !== 'milestone' || node.status === 'completed') continue
    const ind = effectiveIndicatorType(node)
    if (ind === 'leading') {
      leadingMilestoneCount += 1
      continue
    }
    if (ind !== 'lagging') continue
    const childLeaves = (childrenByParent.get(node.id) ?? []).filter(
      (c) =>
        c.tier === 'leaf' &&
        (c.status === 'active' || c.status === 'completed') &&
        effectiveIndicatorType(c) === 'leading',
    )
    if (childLeaves.length > 0) {
      wiredLaggingCount += 1
    } else {
      const pillar = ancestorPillar(node)
      unwiredLaggingMilestones.push({
        id: node.id,
        title: node.title,
        parentId: node.parentId,
        pillarId: pillar?.id ?? null,
        pillarTitle: pillar?.title ?? null,
        indicatorType: 'lagging',
        health: node.health,
        progressPct: node.telemetry.progressPct,
        dueDate: node.dueDate ?? null,
        reason: 'Lagging milestone has no connected controllable leading Leaf Node.',
      })
    }
  }

  const orphanTodos: OrphanTodoItem[] = []
  let linkedTodosCount = 0
  for (const todo of openTodos) {
    if ((todoToNodes.get(todo.id)?.size ?? 0) > 0) {
      linkedTodosCount += 1
      continue
    }
    const due = todo.date ? todo.date.slice(0, 10) : null
    const prioRaw = String(todo.metadata?.priority ?? 'medium')
    const priority: 'low' | 'medium' | 'high' =
      prioRaw === 'high' || prioRaw === 'low' ? prioRaw : 'medium'
    orphanTodos.push({
      id: todo.id,
      title: todo.title,
      content: todo.content,
      date: due,
      isOverdue: Boolean(due && due < todayIso),
      priority,
      tags: todo.tags,
      visibility: todo.visibility,
      deferralCount: Number(todo.metadata?.deferral_count ?? 0),
    })
  }

  const openTodosCount = openTodos.length
  const orphanCount = orphanTodos.length
  const orphanRatioPct =
    openTodosCount > 0 ? Math.round((orphanCount / openTodosCount) * 1000) / 10 : 0

  let score = 100
  if (overCap) score -= Math.min(30, (activePillars.length - ACTIVE_PILLAR_CAP) * 15)
  score -= Math.min(20, overallocatedPillars.length * 10)
  score -= Math.min(36, unwiredLaggingMilestones.length * 12)
  score -= Math.min(25, Math.round(orphanRatioPct * 0.25))
  const alignmentScore = Math.max(0, Math.min(100, score))

  return {
    scope: params.scope,
    currency: params.currency,
    alignmentScore,
    branchAllocation: {
      activePillarCap: ACTIVE_PILLAR_CAP,
      activeCount: activePillars.length,
      maintenanceCount: maintenancePillars.length,
      archivedCount: archivedPillars.length,
      overCap,
      activePillars,
      maintenancePillars,
      archivedPillars,
      overallocatedPillars,
      capacityWarnings,
    },
    indicatorAudit: {
      wiredLaggingCount,
      unwiredLaggingCount: unwiredLaggingMilestones.length,
      leadingMilestoneCount,
      unwiredLaggingMilestones,
    },
    orphanWork: {
      openTodosCount,
      linkedTodosCount,
      orphanCount,
      orphanRatioPct,
      orphanTodos,
      latestWeeklySweep: params.latestSweep,
    },
    tradeOffHistory: params.tradeOffHistory,
    computedAt: new Date().toISOString(),
  }
}

function computeGoalHealth(
  progressPct: number | null,
  isCompleted: boolean,
  status: GoalNodeStatus,
  dueDate: string | null | undefined,
  hasBinding: boolean,
  bindingResolved: boolean,
  todayIso: string,
): GoalHealthStatus {
  if (status === 'completed' || isCompleted) return 'green'
  if (dueDate && dueDate < todayIso) return 'red'
  if (hasBinding && !bindingResolved && progressPct === null) return 'red'
  if (progressPct === null) return 'neutral'
  if (progressPct >= 70) return 'green'
  if (progressPct >= 35) return 'amber'
  return 'red'
}

function resolveDemoGoalMap(params: {
  rawNodes: StoredGoalMapNode[]
  scope: ViewScope
  currency: CurrencyCode
  lens: GoalMapLens
  goals: FinancialGoal[]
  accounts: AccountItem[]
  portfolios: PortfolioSummary[]
  portfolioValuesGbp: Map<string, { valueGbp: number; costGbp: number; count: number }>
  netWorthInCurrency: number
  brainItems: BrainItem[]
  workoutStats: BrainWorkoutStats
}): GoalMapGraph {
  const {
    rawNodes,
    scope,
    currency,
    lens,
    goals,
    accounts,
    portfolios,
    portfolioValuesGbp,
    netWorthInCurrency,
    brainItems,
    workoutStats,
  } = params
  const todayIso = new Date().toISOString().slice(0, 10)
  const visible = rawNodes.filter((n) => {
    if (n.status === 'archived') return false
    if (scope === 'solo') return n.visibility === 'solo'
    return true
  })

  const goalById = new Map(goals.map((g) => [g.id, g]))
  const accById = new Map(accounts.map((a) => [a.id, a]))
  const portById = new Map(portfolios.map((p) => [p.id, p]))
  const brainById = new Map(brainItems.map((b) => [b.id, b]))
  const prByName = new Map(
    workoutStats.exercise_prs.map((pr) => [pr.exercise.toLowerCase(), pr]),
  )

  const directTelemetry = new Map<string, GoalNodeTelemetry>()
  const childrenMap = new Map<string, string[]>()

  for (const node of visible) {
    if (node.parentId) {
      const list = childrenMap.get(node.parentId) ?? []
      list.push(node.id)
      childrenMap.set(node.parentId, list)
    }

    const b = node.binding
    if (!b) {
      if (node.tier === 'leaf') {
        const done = node.status === 'completed'
        directTelemetry.set(node.id, {
          source: 'manual',
          resolved: true,
          metric: 'completion',
          currentValue: done ? 1 : 0,
          targetValue: 1,
          unit: 'status',
          progressPct: done ? 100 : 0,
          displayValue: done ? 'Completed' : node.status === 'paused' ? 'Paused' : 'Active',
          isCompleted: done,
        })
      } else if (node.status === 'completed') {
        directTelemetry.set(node.id, {
          source: 'manual',
          resolved: true,
          progressPct: 100,
          displayValue: 'Completed',
          isCompleted: true,
        })
      } else {
        directTelemetry.set(node.id, {
          source: 'none',
          resolved: true,
          progressPct: null,
          displayValue: '',
          isCompleted: false,
        })
      }
      continue
    }

    const bindCurr: CurrencyCode = b.currency || 'GBP'
    if (b.kind === 'financial_goal') {
      const goal = b.entityId ? goalById.get(b.entityId) : undefined
      if (!goal) {
        directTelemetry.set(node.id, {
          source: 'binding',
          resolved: false,
          bindingKind: b.kind,
          entityId: b.entityId,
          progressPct: null,
          displayValue: 'Linked goal missing',
          isCompleted: node.status === 'completed',
          warning: 'Linked financial goal not found',
        })
      } else {
        const curGbp = goal.effectiveCurrentGbp ?? goal.currentGbp
        const curDisp = convertCurrency(curGbp, 'GBP', currency)
        const tgtDisp = convertCurrency(goal.targetGbp, 'GBP', currency)
        const pct =
          goal.targetGbp > 0
            ? Math.round(Math.min(100, Math.max(0, (curGbp / goal.targetGbp) * 100)) * 10) / 10
            : 0
        directTelemetry.set(node.id, {
          source: 'binding',
          resolved: true,
          bindingKind: b.kind,
          entityId: goal.id,
          entityLabel: goal.title,
          metric: 'progress',
          currentValue: curDisp,
          targetValue: tgtDisp,
          unit: currency,
          progressPct: pct,
          displayValue: `${formatMoney(curDisp, currency, { compact: true })} / ${formatMoney(tgtDisp, currency, { compact: true })}`,
          isCompleted: pct >= 100 || node.status === 'completed',
        })
      }
    } else if (b.kind === 'account') {
      const acc = b.entityId ? accById.get(b.entityId) : undefined
      if (!acc) {
        directTelemetry.set(node.id, {
          source: 'binding',
          resolved: false,
          bindingKind: b.kind,
          entityId: b.entityId,
          progressPct: null,
          displayValue: 'Linked account missing',
          isCompleted: node.status === 'completed',
          warning: 'Linked account not found',
        })
      } else {
        const curDisp = convertCurrency(acc.balance, acc.currency, currency)
        const tgtDisp =
          typeof b.targetValue === 'number'
            ? convertCurrency(b.targetValue, bindCurr, currency)
            : null
        const pct =
          tgtDisp && tgtDisp > 0
            ? Math.round(Math.min(100, Math.max(0, (curDisp / tgtDisp) * 100)) * 10) / 10
            : null
        directTelemetry.set(node.id, {
          source: 'binding',
          resolved: true,
          bindingKind: b.kind,
          entityId: acc.id,
          entityLabel: acc.name,
          metric: 'balance',
          currentValue: curDisp,
          targetValue: tgtDisp,
          unit: currency,
          progressPct: pct,
          displayValue:
            tgtDisp !== null
              ? `${formatMoney(curDisp, currency, { compact: true })} / ${formatMoney(tgtDisp, currency, { compact: true })}`
              : formatMoney(curDisp, currency, { compact: true }),
          isCompleted: (pct !== null && pct >= 100) || node.status === 'completed',
        })
      }
    } else if (b.kind === 'portfolio') {
      const port = b.entityId ? portById.get(b.entityId) : undefined
      if (!port) {
        directTelemetry.set(node.id, {
          source: 'binding',
          resolved: false,
          bindingKind: b.kind,
          entityId: b.entityId,
          progressPct: null,
          displayValue: 'Linked portfolio missing',
          isCompleted: node.status === 'completed',
          warning: 'Linked portfolio not found',
        })
      } else {
        const curGbp = portfolioValuesGbp.get(port.id)?.valueGbp ?? 0
        const curDisp = convertCurrency(curGbp, 'GBP', currency)
        const tgtDisp =
          typeof b.targetValue === 'number'
            ? convertCurrency(b.targetValue, bindCurr, currency)
            : null
        const pct =
          tgtDisp && tgtDisp > 0
            ? Math.round(Math.min(100, Math.max(0, (curDisp / tgtDisp) * 100)) * 10) / 10
            : null
        directTelemetry.set(node.id, {
          source: 'binding',
          resolved: true,
          bindingKind: b.kind,
          entityId: port.id,
          entityLabel: port.name,
          metric: 'value',
          currentValue: curDisp,
          targetValue: tgtDisp,
          unit: currency,
          progressPct: pct,
          displayValue:
            tgtDisp !== null
              ? `${formatMoney(curDisp, currency, { compact: true })} / ${formatMoney(tgtDisp, currency, { compact: true })}`
              : formatMoney(curDisp, currency, { compact: true }),
          isCompleted: (pct !== null && pct >= 100) || node.status === 'completed',
        })
      }
    } else if (b.kind === 'net_worth') {
      const tgtDisp =
        typeof b.targetValue === 'number'
          ? convertCurrency(b.targetValue, bindCurr, currency)
          : null
      const pct =
        tgtDisp && tgtDisp > 0
          ? Math.round(Math.min(100, Math.max(0, (netWorthInCurrency / tgtDisp) * 100)) * 10) / 10
          : null
      directTelemetry.set(node.id, {
        source: 'binding',
        resolved: true,
        bindingKind: b.kind,
        entityLabel: scope === 'solo' ? 'Personal Net Worth' : 'Household Net Worth',
        metric: 'value',
        currentValue: netWorthInCurrency,
        targetValue: tgtDisp,
        unit: currency,
        progressPct: pct,
        displayValue:
          tgtDisp !== null
            ? `${formatMoney(netWorthInCurrency, currency, { compact: true })} / ${formatMoney(tgtDisp, currency, { compact: true })}`
            : formatMoney(netWorthInCurrency, currency, { compact: true }),
        isCompleted: (pct !== null && pct >= 100) || node.status === 'completed',
      })
    } else if (b.kind === 'workout_pr') {
      const exQuery = (b.exerciseName || '').trim()
      const pr = prByName.get(exQuery.toLowerCase())
      const isDist = b.metric === 'max_distance_km'
      const unit = isDist ? 'km' : 'kg'
      if (!pr) {
        directTelemetry.set(node.id, {
          source: 'binding',
          resolved: false,
          bindingKind: b.kind,
          entityLabel: exQuery || 'Exercise PR',
          metric: b.metric || 'max_weight_kg',
          currentValue: 0,
          targetValue: b.targetValue ?? null,
          unit,
          progressPct: b.targetValue ? 0 : null,
          displayValue: b.targetValue ? `0 / ${b.targetValue} ${unit}` : 'No PR logged',
          isCompleted: node.status === 'completed',
          warning: `No workout PR found for '${exQuery || 'exercise'}'`,
        })
      } else {
        const cur = Number(isDist ? (pr.max_distance_km ?? 0) : (pr.max_weight_kg ?? 0))
        const tgt = typeof b.targetValue === 'number' ? b.targetValue : null
        const pct =
          tgt && tgt > 0 ? Math.round(Math.min(100, Math.max(0, (cur / tgt) * 100)) * 10) / 10 : null
        directTelemetry.set(node.id, {
          source: 'binding',
          resolved: true,
          bindingKind: b.kind,
          entityLabel: pr.exercise,
          metric: isDist ? 'max_distance_km' : 'max_weight_kg',
          currentValue: cur,
          targetValue: tgt,
          unit,
          progressPct: pct,
          displayValue: tgt !== null ? `${cur} / ${tgt} ${unit}` : `${cur} ${unit} PR`,
          isCompleted: (pct !== null && pct >= 100) || node.status === 'completed',
        })
      }
    } else if (b.kind === 'workout_metric') {
      const m = b.metric || 'workouts_7d'
      const val =
        m === 'workouts_30d'
          ? workoutStats.workouts_30d
          : m === 'current_streak_days'
            ? workoutStats.current_streak_days
            : m === 'total_workouts'
              ? workoutStats.total_workouts
              : workoutStats.workouts_7d
      const unit = m === 'current_streak_days' ? 'days' : 'workouts'
      const tgt = typeof b.targetValue === 'number' ? b.targetValue : null
      const pct =
        tgt && tgt > 0 ? Math.round(Math.min(100, Math.max(0, (val / tgt) * 100)) * 10) / 10 : null
      directTelemetry.set(node.id, {
        source: 'binding',
        resolved: true,
        bindingKind: b.kind,
        entityLabel:
          m === 'current_streak_days'
            ? 'Workout Streak'
            : m === 'workouts_30d'
              ? 'Workouts (30d)'
              : m === 'total_workouts'
                ? 'Total Workouts'
                : 'Workouts (7d)',
        metric: m,
        currentValue: val,
        targetValue: tgt,
        unit,
        progressPct: pct,
        displayValue: tgt !== null ? `${val} / ${tgt} ${unit}` : `${val} ${unit}`,
        isCompleted: (pct !== null && pct >= 100) || node.status === 'completed',
      })
    } else if (b.kind === 'brain_todo') {
      if (b.entityId) {
        const todo = brainById.get(b.entityId)
        if (!todo || todo.type !== 'todo') {
          directTelemetry.set(node.id, {
            source: 'binding',
            resolved: false,
            bindingKind: b.kind,
            entityId: b.entityId,
            progressPct: null,
            displayValue: 'Linked todo missing',
            isCompleted: node.status === 'completed',
            warning: 'Linked Second Brain todo not found',
          })
        } else {
          const done = todo.status === 'done'
          directTelemetry.set(node.id, {
            source: 'binding',
            resolved: true,
            bindingKind: b.kind,
            entityId: todo.id,
            entityLabel: todo.title,
            metric: 'completion',
            currentValue: done ? 1 : 0,
            targetValue: 1,
            unit: 'todos',
            progressPct: done ? 100 : 0,
            displayValue: done ? 'Done' : 'Open',
            isCompleted: done || node.status === 'completed',
          })
        }
      } else if (b.todoTag) {
        const tag = b.todoTag.toLowerCase().replace(/^#/, '')
        const matched = brainItems.filter(
          (i) => i.type === 'todo' && i.status !== 'archived' && i.tags.includes(tag),
        )
        if (matched.length === 0) {
          directTelemetry.set(node.id, {
            source: 'binding',
            resolved: false,
            bindingKind: b.kind,
            entityLabel: `#${tag} todos`,
            progressPct: null,
            displayValue: `No #${tag} todos`,
            isCompleted: node.status === 'completed',
            warning: `No todos tagged #${tag}`,
          })
        } else {
          const doneCnt = matched.filter((i) => i.status === 'done').length
          const pct = Math.round((doneCnt / matched.length) * 1000) / 10
          directTelemetry.set(node.id, {
            source: 'binding',
            resolved: true,
            bindingKind: b.kind,
            entityLabel: `#${tag} todos`,
            metric: 'completion',
            currentValue: doneCnt,
            targetValue: matched.length,
            unit: 'todos',
            progressPct: pct,
            displayValue: `${doneCnt} / ${matched.length} done`,
            isCompleted: doneCnt === matched.length || node.status === 'completed',
          })
        }
      } else {
        directTelemetry.set(node.id, {
          source: 'binding',
          resolved: false,
          bindingKind: b.kind,
          progressPct: null,
          displayValue: 'Unconfigured todo link',
          isCompleted: node.status === 'completed',
          warning: 'Select a todo or tag',
        })
      }
    } else if (b.kind === 'brain_memory') {
      const mem = b.entityId ? brainById.get(b.entityId) : undefined
      if (!mem) {
        directTelemetry.set(node.id, {
          source: 'binding',
          resolved: false,
          bindingKind: b.kind,
          entityId: b.entityId,
          progressPct: null,
          displayValue: 'Linked memory missing',
          isCompleted: node.status === 'completed',
          warning: 'Linked Second Brain memory not found',
        })
      } else {
        directTelemetry.set(node.id, {
          source: 'binding',
          resolved: true,
          bindingKind: b.kind,
          entityId: mem.id,
          entityLabel: mem.title,
          progressPct: null,
          displayValue: mem.title,
          isCompleted: node.status === 'completed',
          visionExcerpt: mem.content.slice(0, 220),
        })
      }
    }
  }

  for (const tierName of ['milestone', 'pillar', 'core'] as GoalNodeTier[]) {
    for (const node of visible) {
      if (node.tier !== tierName) continue
      const tel = directTelemetry.get(node.id)!
      if (tel.progressPct !== null) continue
      const kids = childrenMap.get(node.id) ?? []
      const pcts: number[] = []
      let doneKids = 0
      for (const cid of kids) {
        const cTel = directTelemetry.get(cid)
        if (!cTel) continue
        if (cTel.isCompleted) doneKids += 1
        if (cTel.progressPct !== null) pcts.push(cTel.progressPct)
      }
      if (pcts.length > 0) {
        const avg = Math.round((pcts.reduce((s, v) => s + v, 0) / pcts.length) * 10) / 10
        tel.progressPct = avg
        if (tel.source === 'none') tel.source = 'rollup'
        if (tierName === 'milestone') {
          tel.displayValue = `${doneKids}/${kids.length} actions`
          tel.isCompleted = (kids.length > 0 && doneKids === kids.length) || node.status === 'completed'
        } else if (!tel.displayValue) {
          tel.displayValue = `${Math.round(avg)}% avg`
        }
      }
    }
  }

  const countsByTier: Record<GoalNodeTier, number> = { core: 0, pillar: 0, milestone: 0, leaf: 0 }
  const pillarHealthCounts: Record<GoalHealthStatus, number> = {
    green: 0,
    amber: 0,
    red: 0,
    neutral: 0,
  }
  const pillarPcts: number[] = []
  const milestonePcts: number[] = []
  let completedLeaves = 0
  let totalLeaves = 0

  const resolvedNodes: GoalMapNode[] = visible.map((n) => {
    const tel = directTelemetry.get(n.id)!
    const health = computeGoalHealth(
      tel.progressPct,
      tel.isCompleted,
      n.status,
      n.dueDate,
      n.binding !== null,
      tel.resolved,
      todayIso,
    )
    countsByTier[n.tier] += 1
    if (n.tier === 'pillar') {
      pillarHealthCounts[health] += 1
      if (tel.progressPct !== null) pillarPcts.push(tel.progressPct)
    } else if (n.tier === 'milestone' && tel.progressPct !== null) {
      milestonePcts.push(tel.progressPct)
    } else if (n.tier === 'leaf') {
      totalLeaves += 1
      if (tel.isCompleted || n.status === 'completed') completedLeaves += 1
    }
    return {
      ...n,
      pillarState: effectivePillarState(n),
      indicatorType: effectiveIndicatorType(n),
      deferralCount: n.deferralCount ?? 0,
      telemetry: tel,
      health,
      childCount: (childrenMap.get(n.id) ?? []).length,
    }
  })

  const visibleIds = new Set(resolvedNodes.map((n) => n.id))
  const edges = resolvedNodes
    .filter((n) => Boolean(n.parentId && visibleIds.has(n.parentId)))
    .map((n) => ({
      id: `e_${n.parentId}_${n.id}`,
      source: n.parentId!,
      target: n.id,
    }))

  const basis = pillarPcts.length > 0 ? pillarPcts : milestonePcts
  const overallProgressPct =
    basis.length > 0
      ? Math.round((basis.reduce((s, v) => s + v, 0) / basis.length) * 10) / 10
      : 0

  const activePillarCount = resolvedNodes.filter(
    (n) => n.tier === 'pillar' && n.status !== 'archived' && n.pillarState === 'active',
  ).length
  const maintenancePillarCount = resolvedNodes.filter(
    (n) => n.tier === 'pillar' && n.status !== 'archived' && n.pillarState === 'maintenance',
  ).length

  return {
    scope,
    currency,
    lens,
    availableLenses: ['telemetry', 'focus', 'alignment'],
    nodes: resolvedNodes,
    edges,
    summary: {
      totalNodes: resolvedNodes.length,
      countsByTier,
      pillarHealthCounts,
      overallProgressPct,
      completedLeaves,
      totalLeaves,
      activePillarCount,
      activePillarCap: ACTIVE_PILLAR_CAP,
      maintenancePillarCount,
    },
    computedAt: new Date().toISOString(),
  }
}

export interface BrainUpsertInput {
  id?: string
  type: BrainItemType
  title: string
  content?: string
  status?: BrainStatus
  date?: string | null
  pinned?: boolean
  tags?: string[]
  searchKeywords?: string[]
  visibility?: BrainVisibility
  metadata?: Record<string, unknown>
}

export interface BrainPatchInput {
  type?: BrainItemType
  title?: string
  content?: string
  status?: BrainStatus
  date?: string | null
  pinned?: boolean
  tags?: string[]
  searchKeywords?: string[]
  visibility?: BrainVisibility
  metadata?: Record<string, unknown>
}

interface RawBrainItem {
  id: string
  type: BrainItemType
  title: string
  content?: string
  status?: BrainStatus
  date?: string | null
  pinned?: boolean
  tags?: string[]
  search_keywords?: string[]
  visibility?: BrainVisibility
  source?: 'web' | 'gemini' | 'cli' | 'mcp'
  metadata?: Record<string, unknown>
  owner_id?: string
  created_at?: string
  updated_at?: string
  completed_at?: string
}

function mapRawBrainItem(raw: RawBrainItem): BrainItem {
  return {
    id: raw.id,
    type: raw.type || 'memory',
    title: raw.title || '',
    content: raw.content || '',
    status: raw.status || (raw.type === 'todo' ? 'open' : 'active'),
    date: raw.date ?? null,
    pinned: Boolean(raw.pinned),
    tags: Array.isArray(raw.tags) ? raw.tags : [],
    searchKeywords: Array.isArray(raw.search_keywords) ? raw.search_keywords : [],
    visibility: raw.visibility || 'solo',
    source: raw.source || 'web',
    metadata: raw.metadata && typeof raw.metadata === 'object' ? raw.metadata : {},
    ownerId: raw.owner_id,
    createdAt: raw.created_at,
    updatedAt: raw.updated_at,
    completedAt: raw.completed_at,
  }
}

function computeDemoWorkoutStats(items: BrainItem[]): BrainWorkoutStats {
  const workouts = items.filter((i) => i.type === 'workout' && i.status !== 'archived')
  if (workouts.length === 0) return EMPTY_WORKOUT_STATS
  const todayIso = new Date().toISOString().slice(0, 10)
  const dayMs = 86_400_000
  const todayTs = Date.parse(todayIso)
  const cut7 = new Date(todayTs - 6 * dayMs).toISOString().slice(0, 10)
  const cut30 = new Date(todayTs - 29 * dayMs).toISOString().slice(0, 10)
  const dateSet = new Set<string>()
  let w7 = 0
  let w30 = 0
  const prMap = new Map<
    string,
    {
      exercise: string
      max_weight_kg?: number | null
      best_reps?: number | null
      best_sets?: number | null
      max_distance_km?: number | null
      sessions: number
      last_date: string
    }
  >()
  for (const w of workouts) {
    const d = (w.date || '').slice(0, 10)
    if (d) dateSet.add(d)
    if (d >= cut7) w7 += 1
    if (d >= cut30) w30 += 1
    const exs = Array.isArray(w.metadata?.exercises)
      ? (w.metadata.exercises as Array<Record<string, unknown>>)
      : []
    for (const ex of exs) {
      const name = String(ex.name || '').trim()
      if (!name) continue
      const key = name.toLowerCase()
      const wt = typeof ex.weight_kg === 'number' ? ex.weight_kg : null
      const dist = typeof ex.distance_km === 'number' ? ex.distance_km : null
      const reps = typeof ex.reps === 'number' ? ex.reps : null
      const sets = typeof ex.sets === 'number' ? ex.sets : null
      const prev = prMap.get(key)
      if (!prev) {
        prMap.set(key, {
          exercise: name,
          max_weight_kg: wt,
          best_reps: reps,
          best_sets: sets,
          max_distance_km: dist,
          sessions: 1,
          last_date: d,
        })
      } else {
        prev.sessions += 1
        if (d > prev.last_date) prev.last_date = d
        if (wt !== null && (prev.max_weight_kg == null || wt > prev.max_weight_kg)) {
          prev.max_weight_kg = wt
          prev.best_reps = reps
          prev.best_sets = sets
        }
        if (dist !== null && (prev.max_distance_km == null || dist > prev.max_distance_km)) {
          prev.max_distance_km = dist
        }
      }
    }
  }
  let currentStreak = 0
  let cursor = dateSet.has(todayIso) ? todayTs : todayTs - dayMs
  while (dateSet.has(new Date(cursor).toISOString().slice(0, 10))) {
    currentStreak += 1
    cursor -= dayMs
  }
  return {
    total_workouts: workouts.length,
    workouts_7d: w7,
    workouts_30d: w30,
    current_streak_days: currentStreak,
    best_streak_days: Math.max(currentStreak, dateSet.size > 0 ? 1 : 0),
    exercise_prs: [...prMap.values()].sort((a, b) => b.sessions - a.sessions).slice(0, 12),
  }
}

const VALID_TABS: TabId[] = ['home', 'wealth', 'spend', 'invest', 'brain', 'documents', 'hub']
const VALID_SCOPES: ViewScope[] = ['solo', 'household']

function readUrlState(): { tab: TabId; port: string; scope: ViewScope; doc: string | null } {
  if (typeof window === 'undefined') return { tab: 'home', port: 'all', scope: 'solo', doc: null }
  const params = new URLSearchParams(window.location.search)
  const rawTab = params.get('tab') as TabId | null
  const tab: TabId = rawTab && VALID_TABS.includes(rawTab) ? rawTab : 'home'
  const port = params.get('port') || 'all'
  const rawScope = params.get('scope') as ViewScope | null
  const scope: ViewScope = rawScope && VALID_SCOPES.includes(rawScope) ? rawScope : 'solo'
  const doc = params.get('doc') || null
  return { tab, port, scope, doc }
}

interface RawDocumentItem {
  id: string
  owner_id?: string
  title?: string
  owner?: string
  category?: string
  tax_year?: string
  lifecycle?: DocumentLifecycle
  issuer?: string
  issue_date?: string | null
  expiry_date?: string | null
  days_remaining?: number | null
  packets?: string[]
  facts?: Record<string, DocumentFactValue>
  summary?: string
  search_keywords?: string[]
  s3_key?: string
  filename?: string
  mime_type?: string
  size_bytes?: number
  sensitivity?: DocumentSensitivity
  pinned_wallet?: boolean
  verified?: boolean
  extraction_status?: 'pending' | 'extracted' | 'failed' | 'manual'
  extraction_provider?: 'gemini' | 'heuristic' | 'manual'
  extraction_error?: string
  source_path?: string
  preview_url?: string | null
  download_url?: string | null
  created_at?: string
  updated_at?: string
}

function mapRawDocument(raw: RawDocumentItem): DocumentItem {
  const expiryDate = raw.expiry_date ?? null
  const computed = computeDocumentLifecycle(expiryDate, raw.lifecycle)
  return {
    id: raw.id,
    ownerId: raw.owner_id || '',
    title: raw.title || raw.filename || 'Untitled Document',
    owner: raw.owner || 'Household',
    category: raw.category || 'Other',
    taxYear: raw.tax_year || 'Evergreen',
    lifecycle: raw.lifecycle || computed.lifecycle,
    issuer: raw.issuer || '',
    issueDate: raw.issue_date ?? null,
    expiryDate,
    daysRemaining:
      typeof raw.days_remaining === 'number' ? raw.days_remaining : computed.daysRemaining,
    packets: Array.isArray(raw.packets) ? raw.packets.map(String) : [],
    facts: raw.facts && typeof raw.facts === 'object' ? { ...raw.facts } : {},
    summary: raw.summary || '',
    searchKeywords: Array.isArray(raw.search_keywords) ? raw.search_keywords.map(String) : [],
    s3Key: raw.s3_key || '',
    filename: raw.filename || '',
    mimeType: raw.mime_type || 'application/pdf',
    sizeBytes: Number(raw.size_bytes ?? 0),
    sensitivity: raw.sensitivity || 'mcp_readable',
    pinnedWallet: Boolean(raw.pinned_wallet),
    verified: Boolean(raw.verified),
    extractionStatus: raw.extraction_status || 'extracted',
    extractionProvider: raw.extraction_provider || 'heuristic',
    extractionError: raw.extraction_error || '',
    sourcePath: raw.source_path || '',
    previewUrl: raw.preview_url ?? null,
    downloadUrl: raw.download_url ?? null,
    createdAt: raw.created_at || new Date().toISOString(),
    updatedAt: raw.updated_at || new Date().toISOString(),
  }
}

function scoreDemoDocument(doc: DocumentItem, query: string): number {
  const q = query.trim().toLowerCase()
  if (!q) return 1
  const tokens = q.split(/\s+/).filter(Boolean)
  const kwText = doc.searchKeywords.join(' ').toLowerCase()
  const factsText = Object.entries(doc.facts)
    .map(([k, v]) => `${k} ${String(v)}`)
    .join(' ')
    .toLowerCase()
  const titleText = doc.title.toLowerCase()
  const metaText = `${doc.owner} ${doc.category} ${doc.taxYear} ${doc.issuer} ${doc.packets.join(' ')} ${doc.filename}`.toLowerCase()
  const summaryText = doc.summary.toLowerCase()

  let score = 0
  if (titleText.includes(q)) score += 6
  if (kwText.includes(q)) score += 5
  if (factsText.includes(q)) score += 5
  if (metaText.includes(q)) score += 3
  if (summaryText.includes(q)) score += 2

  for (const tok of tokens) {
    if (kwText.includes(tok)) score += 3.5
    if (factsText.includes(tok)) score += 3.2
    if (titleText.includes(tok)) score += 3.0
    if (metaText.includes(tok)) score += 2.0
    if (summaryText.includes(tok)) score += 1.0
  }
  return score
}

export interface DocumentUploadOptions {
  owner?: string
  category?: string
  taxYear?: string
  sensitivity?: DocumentSensitivity
  packets?: string[]
  autoExtract?: boolean
}

export interface DocumentPatchInput {
  title?: string
  owner?: string
  category?: string
  taxYear?: string
  lifecycle?: DocumentLifecycle
  issuer?: string
  issueDate?: string | null
  expiryDate?: string | null
  packets?: string[]
  facts?: Record<string, DocumentFactValue>
  replaceFacts?: boolean
  summary?: string
  searchKeywords?: string[]
  sensitivity?: DocumentSensitivity
  pinnedWallet?: boolean
  verified?: boolean
}

export interface ExpensePreviewRow {
  row_id: string
  date: string
  month: string
  merchant: string
  amount: number
  amount_gbp: number
  currency: CurrencyCode
  category: string
  uncategorized: boolean
  is_joint: boolean
  is_duplicate: boolean
  is_likely_transfer: boolean
  selected: boolean
}

export interface ExpensePreviewResponse {
  detected_bank: string
  total_rows: number
  duplicates_count: number
  transfers_count: number
  rows: ExpensePreviewRow[]
}

interface ArcaContextValue {
  mode: 'demo' | 'live'
  authenticated: boolean
  userId: string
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
  refreshData: () => Promise<void>
  activeTab: TabId
  setActiveTab: (tab: TabId) => void
  brainSubTab: BrainSubTab
  setBrainSubTab: (sub: BrainSubTab) => void
  openGoalMindMap: () => void
  selectedInvestPortfolio: string
  setSelectedInvestPortfolio: (portfolioId: string) => void
  openPortfolioInInvest: (portfolioId: string) => void
  currency: CurrencyCode
  setCurrency: (c: CurrencyCode) => void
  scope: ViewScope
  setScope: (s: ViewScope) => void
  quickAddOpen: boolean
  openQuickAdd: (initialMode?: QuickAddMode) => void
  closeQuickAdd: () => void
  quickAddMode: QuickAddMode
  brainItems: BrainItem[]
  brainWorkoutStats: BrainWorkoutStats
  brainLoading: boolean
  loadBrain: () => Promise<void>
  upsertBrainItem: (input: BrainUpsertInput) => Promise<BrainItem | null>
  patchBrainItem: (itemId: string, patch: BrainPatchInput) => Promise<void>
  deleteBrainItem: (itemId: string) => Promise<void>
  documents: DocumentItem[]
  documentsLoading: boolean
  selectedDocumentId: string | null
  openDocumentInspector: (docId: string) => void
  closeDocumentInspector: () => void
  loadDocuments: () => Promise<void>
  searchDocuments: (query: string) => Promise<DocumentItem[]>
  uploadDocument: (file: File, opts?: DocumentUploadOptions) => Promise<DocumentItem | null>
  updateDocument: (docId: string, patch: DocumentPatchInput) => Promise<DocumentItem | null>
  deleteDocument: (docId: string) => Promise<void>
  reextractDocument: (docId: string, forceOverwrite?: boolean) => Promise<DocumentItem | null>
  goalMap: GoalMapGraph
  goalMapLoading: boolean
  goalMapLens: GoalMapLens
  setGoalMapLens: (lens: GoalMapLens) => void
  loadGoalMap: () => Promise<void>
  upsertGoalNode: (input: GoalNodeUpsertInput) => Promise<GoalMapNode | null>
  patchGoalNode: (nodeId: string, patch: GoalNodePatchInput) => Promise<void>
  deleteGoalNode: (nodeId: string, cascade?: boolean) => Promise<void>
  focusSprints: FocusSprint[]
  focusTelemetry: FocusTelemetry
  focusLoading: boolean
  loadFocusTelemetry: () => Promise<void>
  logFocusSprint: (input: FocusSprintInput) => Promise<FocusSprintResult | null>
  updateMilestonePremortem: (
    nodeId: string,
    likelyFailurePoint: string,
    recoveryRule: string,
  ) => Promise<void>
  alignmentAudit: GoalAlignmentAudit
  alignmentLoading: boolean
  executiveReviews: ExecutiveReviewMemo[]
  loadAlignmentAudit: () => Promise<void>
  resolveOrphanTodo: (
    todoId: string,
    action: OrphanResolveAction,
    opts?: { goalNodeId?: string; deferDays?: number; deferUntil?: string },
  ) => Promise<void>
  runOrphanSweep: () => Promise<void>
  generateExecutiveReview: (opts?: {
    quarter?: string
    stagnantDays?: number
    saveToBrain?: boolean
  }) => Promise<ExecutiveReviewMemo | null>
  loadExecutiveReviews: () => Promise<void>
  accounts: AccountItem[]
  allAccounts: AccountItem[]
  syncedEquityPortfolios: SyncedPortfolioAccount[]
  equitiesTotalInCurrency: number
  commodityPrices: CommodityPriceMap
  netWorthHistory: NetWorthPoint[]
  budget: MonthlyBudget
  latestDigest: MonthlyDigest | null
  accountTxns: AccountTransaction[]
  expenses: ExpenseItem[]
  availableCategories: string[]
  rules: CategoryRule[]
  portfolios: PortfolioSummary[]
  holdings: PortfolioHolding[]
  goals: FinancialGoal[]
  automations: AutomationJob[]
  netWorthInCurrency: number
  assetsInCurrency: number
  liabilitiesInCurrency: number
  addExpense: (input: {
    merchant: string
    category: string
    amount: number
    isJoint: boolean
    isRefund?: boolean
  }) => void
  updateExpense: (
    expenseId: string,
    patch: {
      merchant?: string
      category?: string
      amount?: number
      isJoint?: boolean
      isRefund?: boolean
    },
  ) => Promise<void>
  deleteExpense: (expenseId: string) => Promise<void>
  categorizeExpense: (expenseId: string, category: string, saveRule?: boolean) => void
  createCategoryRule: (pattern: string, category: string) => Promise<void>
  deleteCategoryRule: (ruleId: string) => Promise<void>
  saveBudget: (monthlyLimit: number, categoryLimits?: Record<string, number>) => Promise<void>
  uploadExpensesCsv: (file: File, isJoint?: boolean) => Promise<string>
  previewExpensesCsv: (file: File, isJoint?: boolean) => Promise<ExpensePreviewResponse>
  commitExpensesCsv: (
    items: Array<{
      date: string
      merchant: string
      amount: number
      currency: CurrencyCode
      category: string
      is_joint: boolean
    }>,
  ) => Promise<string>
  backfillNetWorthHistory: (months?: number) => Promise<void>
  uploadAccountStatementCsv: (
    accountId: string,
    file: File,
    applyBalance?: boolean,
  ) => Promise<string>
  uploadBrokerCsv: (portfolioId: string, file: File) => Promise<string>
  createAccount: (input: {
    name: string
    institution: string
    classification: 'asset' | 'liability'
    accountClass: AccountItem['accountClass']
    balance: number
    currency: CurrencyCode
    commodityType?: CommodityType
    weightGrams?: number
    costBasis?: number
  }) => Promise<void>
  updateAccountBalance: (accountId: string, balance: number) => Promise<void>
  updateAccount: (
    accountId: string,
    patch: {
      name?: string
      institution?: string
      balance?: number
      currency?: CurrencyCode
      accountClass?: AccountItem['accountClass']
      commodityType?: CommodityType
      weightGrams?: number
      costBasis?: number
    },
  ) => Promise<void>
  deleteAccount: (accountId: string) => Promise<void>
  loadAccountTransactions: (accountId: string) => Promise<AccountTransaction[]>
  addAccountTransaction: (
    accountId: string,
    input: {
      amount: number
      type: 'income' | 'expense'
      category: string
      description: string
      date?: string
    },
  ) => Promise<void>
  createPortfolio: (input: { name: string; broker: string }) => Promise<void>
  deletePortfolio: (portfolioId: string) => Promise<void>
  upsertHolding: (
    portfolioId: string,
    input: {
      ticker: string
      name?: string
      shares: number
      avgCost: number
      currency: CurrencyCode
      market?: 'US' | 'UK' | 'IN'
    },
  ) => Promise<void>
  deleteHolding: (portfolioId: string, ticker: string) => Promise<void>
  recordManualTrade: (
    portfolioId: string,
    input: {
      action: 'buy' | 'sell' | 'deposit' | 'withdraw' | 'dividend'
      ticker?: string
      name?: string
      shares?: number
      price?: number
      total?: number
      currency: CurrencyCode
      executedAt?: string
    },
  ) => Promise<void>
  createGoal: (input: {
    title: string
    category: string
    targetAmount: number
    currentAmount: number
    targetDate: string
    linkedLabel: string
    linkedAccountIds?: string[]
    linkedPortfolioIds?: string[]
    isShared?: boolean
    monthlyContribution?: number
  }) => Promise<void>
  updateGoal: (
    goalId: string,
    patch: {
      title?: string
      category?: string
      targetAmount?: number
      currentAmount?: number
      targetDate?: string
      linkedLabel?: string
      linkedAccountIds?: string[]
      linkedPortfolioIds?: string[]
      isShared?: boolean
      monthlyContribution?: number
    },
  ) => Promise<void>
  deleteGoal: (goalId: string) => Promise<void>
  addTransfer: (input: { fromId: string; toId: string; amount: number; note: string }) => void
  addGoalContribution: (goalId: string, amount: number) => void
  toggleAutomation: (id: string) => void
  runAutomationNow: (id: string) => void
  createInviteCode: () => Promise<string>
  joinHousehold: (inviteCode: string) => Promise<void>
}

const ArcaContext = createContext<ArcaContextValue | null>(null)

export function ArcaProvider({ children }: { children: ReactNode }) {
  const cognitoEnabled = isCognitoConfigured()
  const initialSession = useMemo(() => loadSession(), [])
  const [session, setSession] = useState<CognitoSession | null>(initialSession)
  const initialMode: 'demo' | 'live' = cognitoEnabled && initialSession ? 'live' : 'demo'
  const [mode, setMode] = useState<'demo' | 'live'>(initialMode)
  const [authenticated, setAuthenticated] = useState<boolean>(() =>
    cognitoEnabled ? Boolean(initialSession) : true,
  )

  const initialUrl = readUrlState()
  const [activeTab, setActiveTabState] = useState<TabId>(initialUrl.tab)
  const [brainSubTab, setBrainSubTab] = useState<BrainSubTab>('all')
  const [selectedInvestPortfolio, setSelectedInvestPortfolioState] = useState<string>(initialUrl.port)
  const [currency, setCurrency] = useState<CurrencyCode>('GBP')
  const [scope, setScopeState] = useState<ViewScope>(initialUrl.scope)
  const [quickAddOpen, setQuickAddOpen] = useState(false)
  const [quickAddMode, setQuickAddMode] = useState<QuickAddMode>('expense')
  const [brainItems, setBrainItems] = useState<BrainItem[]>(() =>
    initialMode === 'live' ? [] : INITIAL_BRAIN_ITEMS,
  )
  const [brainWorkoutStats, setBrainWorkoutStats] = useState<BrainWorkoutStats>(() =>
    initialMode === 'live' ? EMPTY_WORKOUT_STATS : computeDemoWorkoutStats(INITIAL_BRAIN_ITEMS),
  )
  const [brainStatsScope, setBrainStatsScope] = useState<ViewScope | null>(null)
  const [brainLoading, setBrainLoading] = useState(false)
  const [documents, setDocuments] = useState<DocumentItem[]>(() =>
    initialMode === 'live' ? [] : INITIAL_DOCUMENTS,
  )
  const [documentsLoading, setDocumentsLoading] = useState(false)
  const [selectedDocumentId, setSelectedDocumentId] = useState<string | null>(initialUrl.doc)
  const [demoGoalNodes, setDemoGoalNodes] = useState<StoredGoalMapNode[]>(() =>
    initialMode === 'live' ? [] : INITIAL_GOAL_MAP_NODES,
  )
  const [liveGoalMap, setLiveGoalMap] = useState<GoalMapGraph>(() =>
    emptyGoalMapGraph(initialUrl.scope, 'GBP', 'telemetry'),
  )
  const [goalMapLens, setGoalMapLens] = useState<GoalMapLens>('telemetry')
  const [goalMapLoading, setGoalMapLoading] = useState(false)
  const [demoFocusSprints, setDemoFocusSprints] = useState<FocusSprint[]>(() =>
    initialMode === 'live' ? [] : INITIAL_FOCUS_SPRINTS,
  )
  const [liveFocusSprints, setLiveFocusSprints] = useState<FocusSprint[]>([])
  const [liveFocusTelemetry, setLiveFocusTelemetry] = useState<FocusTelemetry>(() =>
    emptyFocusTelemetry(initialUrl.scope),
  )
  const [focusLoading, setFocusLoading] = useState(false)
  const [liveAlignmentAudit, setLiveAlignmentAudit] = useState<GoalAlignmentAudit>(() =>
    emptyAlignmentAudit(initialUrl.scope, 'GBP'),
  )
  const [alignmentLoading, setAlignmentLoading] = useState(false)
  const [demoTradeOffHistory, setDemoTradeOffHistory] = useState<TradeOffAuditEntry[]>([])
  const [demoLatestSweep, setDemoLatestSweep] = useState<WeeklyOrphanSweep | null>(null)
  const [demoExecutiveReviews, setDemoExecutiveReviews] = useState<ExecutiveReviewMemo[]>([])
  const [liveExecutiveReviews, setLiveExecutiveReviews] = useState<ExecutiveReviewMemo[]>([])

  // Never seed live signed-in sessions with dummy/demo data
  const [accounts, setAccounts] = useState<AccountItem[]>(() =>
    initialMode === 'live' ? [] : INITIAL_ACCOUNTS,
  )
  const [userId, setUserId] = useState<string>(() =>
    initialMode === 'live' ? '' : 'demo-user',
  )
  const [userName, setUserName] = useState<string>(() =>
    initialMode === 'live'
      ? initialSession?.email?.split('@')[0] || 'Account'
      : 'Demo User',
  )
  const [householdMembers, setHouseholdMembers] = useState<HouseholdMember[]>([])
  const [busyCount, setBusyCount] = useState(0)
  const [busyLabel, setBusyLabel] = useState<string | null>(null)
  const [toast, setToast] = useState<ToastMessage | null>(null)
  const [accountTxns, setAccountTxns] = useState<AccountTransaction[]>(() =>
    initialMode === 'live' ? [] : INITIAL_ACCOUNT_TXNS,
  )
  const [expenses, setExpenses] = useState<ExpenseItem[]>(() =>
    initialMode === 'live' ? [] : INITIAL_EXPENSES,
  )
  const [rules, setRules] = useState<CategoryRule[]>(() =>
    initialMode === 'live' ? [] : INITIAL_RULES,
  )
  const [portfolios, setPortfolios] = useState<PortfolioSummary[]>(() =>
    initialMode === 'live' ? [] : PORTFOLIOS,
  )
  const [holdings, setHoldings] = useState<PortfolioHolding[]>(() =>
    initialMode === 'live' ? [] : INITIAL_HOLDINGS,
  )
  const [rawGoals, setRawGoals] = useState<FinancialGoal[]>(() =>
    initialMode === 'live' ? [] : INITIAL_GOALS,
  )
  const [automations, setAutomations] = useState<AutomationJob[]>(() =>
    initialMode === 'live' ? [] : INITIAL_AUTOMATIONS,
  )
  const [netWorthHistory, setNetWorthHistory] = useState<NetWorthPoint[]>([])
  const [commodityPrices, setCommodityPrices] = useState<CommodityPriceMap>(DEFAULT_COMMODITY_PRICES)
  const [budget, setBudget] = useState<MonthlyBudget>({ monthlyLimitGbp: 0, categoryLimitsGbp: {} })
  const [latestDigest, setLatestDigest] = useState<MonthlyDigest | null>(null)

  const pushUrlState = useCallback((tab: TabId, port: string) => {
    if (typeof window === 'undefined' || !window.history?.replaceState) return
    try {
      const url = new URL(window.location.href)
      url.searchParams.set('tab', tab)
      if (tab === 'invest' && port && port !== 'all') {
        url.searchParams.set('port', port)
      } else {
        url.searchParams.delete('port')
      }
      window.history.pushState({ tab, port }, '', url.toString())
    } catch {
      // Ignore in restricted environments
    }
  }, [])

  const setActiveTab = useCallback(
    (tab: TabId) => {
      setActiveTabState(tab)
      pushUrlState(tab, selectedInvestPortfolio)
    },
    [pushUrlState, selectedInvestPortfolio],
  )

  const setSelectedInvestPortfolio = useCallback(
    (port: string) => {
      setSelectedInvestPortfolioState(port)
      if (activeTab === 'invest') pushUrlState('invest', port)
    },
    [activeTab, pushUrlState],
  )

  const setScope = useCallback((next: ViewScope) => {
    setScopeState(next)
    if (typeof window === 'undefined' || !window.history?.replaceState) return
    try {
      const url = new URL(window.location.href)
      if (url.searchParams.has('scope')) {
        if (next === 'solo') {
          url.searchParams.delete('scope')
        } else {
          url.searchParams.set('scope', next)
        }
        window.history.replaceState(window.history.state, '', url.toString())
      }
    } catch {
      // Ignore in restricted environments
    }
  }, [])

  useEffect(() => {
    if (typeof window === 'undefined') return
    const onPop = () => {
      const next = readUrlState()
      setActiveTabState(next.tab)
      setSelectedInvestPortfolioState(next.port)
      setScopeState(next.scope)
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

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
        const gateErr = parseTradeOffGateError(err)
        if (gateErr) {
          throw gateErr
        }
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

  const syncFromApi = useCallback(async () => {
    setBusyCount((c) => c + 1)
    setBusyLabel('Syncing live data...')
    try {
      const boot = await apiFetch<{
        me: { user_id: string; name?: string; email?: string; members?: HouseholdMember[] }
        fx?: { rates?: Partial<Record<CurrencyCode, number>> }
        commodity_prices?: Record<string, Record<string, unknown>>
        accounts?: Array<Record<string, unknown>>
        expenses?: Array<Record<string, unknown>>
        rules?: Array<Record<string, unknown>>
        unified?: {
          portfolios?: Array<Record<string, unknown>>
          holdings?: Array<Record<string, unknown>>
        }
        goals?: Array<Record<string, unknown>>
        automations?: Array<Record<string, unknown>>
        net_worth_history?: Array<Record<string, unknown>>
        budget?: { monthly_limit_gbp?: number; category_limits_gbp?: Record<string, number> }
        latest_digest?: Record<string, unknown>
        brain_briefing?: {
          pinned_memories?: RawBrainItem[]
          open_todos?: RawBrainItem[]
          recent_workouts?: RawBrainItem[]
          workout_stats?: BrainWorkoutStats
        }
      }>('/api/v1/bootstrap')

      const me = boot.me
      const fxResp = boot.fx ?? {}
      const accs = Array.isArray(boot.accounts) ? boot.accounts : []
      const exps = Array.isArray(boot.expenses) ? boot.expenses : []
      const rls = Array.isArray(boot.rules) ? boot.rules : []
      const unified = boot.unified ?? {}
      const gls = Array.isArray(boot.goals) ? boot.goals : []
      const autos = Array.isArray(boot.automations) ? boot.automations : []
      const nwHist = Array.isArray(boot.net_worth_history) ? boot.net_worth_history : []
      const budResp = boot.budget ?? { monthly_limit_gbp: 0, category_limits_gbp: {} }
      const digResp: Record<string, unknown> = boot.latest_digest ?? { has_digest: false }

      if (fxResp.rates) setLiveFxRates(fxResp.rates)
      if (boot.commodity_prices && typeof boot.commodity_prices === 'object') {
        const nextPrices: CommodityPriceMap = { ...DEFAULT_COMMODITY_PRICES }
        for (const key of ['gold_24k', 'gold_22k', 'gold_18k', 'silver'] as CommodityType[]) {
          const raw = boot.commodity_prices[key]
          if (raw) {
            nextPrices[key] = {
              label: String(raw.label || DEFAULT_COMMODITY_PRICES[key].label),
              ticker: String(raw.ticker || DEFAULT_COMMODITY_PRICES[key].ticker),
              purity: Number(raw.purity || DEFAULT_COMMODITY_PRICES[key].purity),
              perGramUsd: Number(raw.per_gram_usd || DEFAULT_COMMODITY_PRICES[key].perGramUsd),
              perGramGbp: Number(raw.per_gram_gbp || DEFAULT_COMMODITY_PRICES[key].perGramGbp),
              perGramInr: Number(raw.per_gram_inr || DEFAULT_COMMODITY_PRICES[key].perGramInr),
              spotOzUsd: Number(raw.spot_oz_usd || DEFAULT_COMMODITY_PRICES[key].spotOzUsd),
              dayChangePct: Number(raw.day_change_pct || 0),
            }
          }
        }
        setCommodityPrices(nextPrices)
      }

      const myId = me.user_id
      if (myId) setUserId(myId)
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
        accs.map((a) => {
          const updatedIso = typeof a.updated_at === 'string' ? a.updated_at : undefined
          const ctype = a.commodity_type ? (String(a.commodity_type) as CommodityType) : undefined
          return {
            id: String(a.id),
            name: String(a.name),
            institution: String(a.institution || ''),
            classification: a.classification === 'liability' ? 'liability' : 'asset',
            accountClass: (a.account_class as AccountItem['accountClass']) || 'cash',
            balance: Number(a.balance || 0),
            currency: (a.currency as CurrencyCode) || 'GBP',
            commodityType: ctype,
            weightGrams: a.weight_grams !== undefined ? Number(a.weight_grams) : undefined,
            costBasis: a.cost_basis !== undefined ? Number(a.cost_basis) : undefined,
            liveUnitPrice: a.live_unit_price !== undefined ? Number(a.live_unit_price) : undefined,
            dayChangePct: a.day_change_pct !== undefined ? Number(a.day_change_pct) : undefined,
            owner: String(a.owner_id || myId) === myId ? 'me' : 'partner',
            ownerName: resolveOwnerName(a.owner_id),
            updatedAt: updatedIso,
            updatedLabel: ctype ? 'Live spot' : formatRelativeFreshness(updatedIso, 'Synced').label,
          }
        }),
      )

      setExpenses(
        exps.map((e) => {
          const amountGbp = Number(e.amount_gbp ?? e.amount ?? 0)
          const isRefund = Boolean(e.is_refund) || amountGbp < 0
          return {
            id: String(e.id),
            date: String(e.date),
            month: String(e.month),
            merchant: String(e.merchant),
            category: String(e.category),
            amountGbp,
            isJoint: Boolean(e.is_joint),
            isRefund,
            entryType: e.entry_type === 'credit' || isRefund ? 'credit' : 'expense',
            owner: String(e.owner_id || myId) === myId ? 'me' : 'partner',
            ownerName: resolveOwnerName(e.owner_id),
            uncategorized: Boolean(e.uncategorized),
          }
        }),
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

      setRawGoals(
        gls.map((g) => ({
          id: String(g.id),
          title: String(g.title),
          category: String(g.category || 'Savings'),
          targetGbp: Number(g.target_gbp || 0),
          currentGbp: Number(g.current_gbp || 0),
          targetDate: String(g.target_date || '2028-01-01'),
          linkedLabel: String(g.linked_label || 'Manual'),
          linkedAccountIds: Array.isArray(g.linked_account_ids)
            ? g.linked_account_ids.map(String)
            : [],
          linkedPortfolioIds: Array.isArray(g.linked_portfolio_ids)
            ? g.linked_portfolio_ids.map(String)
            : [],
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

      if (Array.isArray(nwHist)) {
        setNetWorthHistory(
          nwHist
            .filter((pt) => Boolean(pt.date))
            .map((pt) => ({
              date: String(pt.date),
              totalAssetsGbp: Number(pt.total_assets_gbp || 0),
              totalLiabilitiesGbp: Number(pt.total_liabilities_gbp || 0),
              netWorthGbp: Number(pt.net_worth_gbp || 0),
            })),
        )
      }

      setBudget({
        monthlyLimitGbp: Number(budResp.monthly_limit_gbp || 0),
        categoryLimitsGbp: budResp.category_limits_gbp || {},
      })

      if (digResp && digResp.has_digest) {
        const rawTop = Array.isArray(digResp.top_categories)
          ? (digResp.top_categories as Array<Record<string, unknown>>)
          : []
        setLatestDigest({
          hasDigest: true,
          month: String(digResp.month || ''),
          prevMonth: digResp.prev_month ? String(digResp.prev_month) : null,
          spendGbp: Number(digResp.spend_gbp || 0),
          prevSpendGbp: Number(digResp.prev_spend_gbp || 0),
          spendMomPct:
            digResp.spend_mom_pct !== null && digResp.spend_mom_pct !== undefined
              ? Number(digResp.spend_mom_pct)
              : null,
          jointSpendGbp: Number(digResp.joint_spend_gbp || 0),
          topCategories: rawTop.map((c) => ({
            category: String(c.category || ''),
            amountGbp: Number(c.amount_gbp || 0),
          })),
          netWorthGbp: Number(digResp.net_worth_gbp || 0),
          totalAssetsGbp: Number(digResp.total_assets_gbp || 0),
          totalLiabilitiesGbp: Number(digResp.total_liabilities_gbp || 0),
          goalsCount: Number(digResp.goals_count || 0),
          generatedAt: digResp.generated_at ? String(digResp.generated_at) : undefined,
        })
      } else {
        setLatestDigest(null)
      }

      if (boot.brain_briefing) {
        const bb = boot.brain_briefing
        const seen = new Map<string, BrainItem>()
        for (const raw of [
          ...(bb.pinned_memories || []),
          ...(bb.open_todos || []),
          ...(bb.recent_workouts || []),
        ]) {
          const mapped = mapRawBrainItem(raw)
          seen.set(mapped.id, mapped)
        }
        setBrainItems((prev) => {
          // Merge briefing items into existing brain state without wiping loaded history
          const merged = new Map(prev.map((i) => [i.id, i]))
          for (const [id, it] of seen.entries()) merged.set(id, it)
          return [...merged.values()]
        })
        if (bb.workout_stats) {
          setBrainWorkoutStats(bb.workout_stats)
          setBrainStatsScope('household')
        }
      }
    } catch (err: unknown) {
      if (err instanceof ApiError && err.status === 401 && cognitoEnabled) {
        clearSession()
        setSession(null)
        setAuthenticated(false)
        showToast('error', 'Session expired — please sign in again.')
      } else {
        showToast('error', 'Could not sync live data. Tap Refresh to retry.')
      }
    } finally {
      setBusyCount((c) => {
        const next = Math.max(0, c - 1)
        if (next === 0) setBusyLabel(null)
        return next
      })
    }
  }, [cognitoEnabled, showToast])

  useEffect(() => {
    if (mode === 'live' && authenticated) {
      void syncFromApi()
    }
  }, [mode, authenticated, syncFromApi])

  const refreshData = useCallback(async () => {
    if (mode === 'live') {
      await syncFromApi()
      showToast('success', 'Live quotes & balances refreshed')
    } else {
      showToast('info', 'Demo data refreshed')
    }
  }, [mode, syncFromApi, showToast])

  const signInSuccess = (newSession: CognitoSession) => {
    setSession(newSession)
    setAccounts([])
    setPortfolios([])
    setHoldings([])
    setExpenses([])
    setRawGoals([])
    setRules([])
    setAutomations([])
    setBrainItems([])
    setBrainWorkoutStats(EMPTY_WORKOUT_STATS)
    setBrainStatsScope(null)
    setDemoGoalNodes([])
    setLiveGoalMap(emptyGoalMapGraph(scope, currency, goalMapLens))
    setDemoFocusSprints([])
    setLiveFocusSprints([])
    setLiveFocusTelemetry(emptyFocusTelemetry(scope))
    setUserName(newSession.email?.split('@')[0] || 'Account')
    setMode('live')
    setAuthenticated(true)
  }

  const enterDemo = () => {
    setAccounts(INITIAL_ACCOUNTS)
    setAccountTxns(INITIAL_ACCOUNT_TXNS)
    setExpenses(INITIAL_EXPENSES)
    setRules(INITIAL_RULES)
    setPortfolios(PORTFOLIOS)
    setHoldings(INITIAL_HOLDINGS)
    setRawGoals(INITIAL_GOALS)
    setAutomations(INITIAL_AUTOMATIONS)
    setBrainItems(INITIAL_BRAIN_ITEMS)
    setBrainWorkoutStats(computeDemoWorkoutStats(INITIAL_BRAIN_ITEMS))
    setBrainStatsScope(null)
    setDemoGoalNodes(INITIAL_GOAL_MAP_NODES)
    setDemoFocusSprints(INITIAL_FOCUS_SPRINTS)
    setUserName('Demo User')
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

  const openPortfolioInInvest = useCallback(
    (portfolioId: string) => {
      setSelectedInvestPortfolioState(portfolioId)
      setActiveTabState('invest')
      pushUrlState('invest', portfolioId)
    },
    [pushUrlState],
  )

  const openGoalMindMap = useCallback(() => {
    setBrainSubTab('goal_map')
    setActiveTabState('brain')
    pushUrlState('brain', selectedInvestPortfolio)
  }, [pushUrlState, selectedInvestPortfolio])

  const nonBrokerageAccounts = useMemo(
    () => accounts.filter((a) => a.accountClass !== 'brokerage'),
    [accounts],
  )

  const scopedAccounts = useMemo(
    () => nonBrokerageAccounts.filter((a) => scope === 'household' || a.owner === 'me'),
    [nonBrokerageAccounts, scope],
  )

  const allPortfolioValuesGbp = useMemo(() => {
    const byPort = new Map<string, { valueGbp: number; costGbp: number; count: number }>()
    for (const h of holdings) {
      const valGbp = convertCurrency(h.shares * h.price, h.currency, 'GBP')
      const costGbp = convertCurrency(h.shares * h.avgCost, h.currency, 'GBP')
      const prev = byPort.get(h.portfolioId) ?? { valueGbp: 0, costGbp: 0, count: 0 }
      prev.valueGbp += valGbp
      prev.costGbp += costGbp
      prev.count += 1
      byPort.set(h.portfolioId, prev)
    }
    return byPort
  }, [holdings])

  const syncedEquityPortfolios = useMemo<SyncedPortfolioAccount[]>(() => {
    const visiblePorts =
      scope === 'household' ? portfolios : portfolios.filter((p) => p.owner === 'me')
    return visiblePorts
      .map((p): SyncedPortfolioAccount => {
        const agg = allPortfolioValuesGbp.get(p.id) ?? { valueGbp: 0, costGbp: 0, count: 0 }
        const valCurr = convertCurrency(agg.valueGbp, 'GBP', currency)
        const costCurr = convertCurrency(agg.costGbp, 'GBP', currency)
        const pnl = valCurr - costCurr
        const pnlPct = costCurr > 0 ? (pnl / costCurr) * 100 : 0
        return {
          portfolioId: p.id,
          name: p.name,
          broker: p.broker,
          owner: p.owner,
          ownerName: p.ownerName || (p.owner === 'me' ? 'You' : 'Partner'),
          holdingsCount: agg.count,
          valueInCurrency: valCurr,
          valueGbp: agg.valueGbp,
          costInCurrency: costCurr,
          pnlInCurrency: pnl,
          pnlPct,
        }
      })
      .filter((p) => p.holdingsCount > 0 || p.valueInCurrency > 0)
      .sort((a, b) => b.valueInCurrency - a.valueInCurrency)
  }, [portfolios, allPortfolioValuesGbp, scope, currency])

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

  // Auto-resolve live balances for any Goal linked to Accounts and/or Equity Portfolios
  const goals = useMemo<FinancialGoal[]>(() => {
    const accMap = new Map(nonBrokerageAccounts.map((a) => [a.id, a]))
    const portMap = new Map(portfolios.map((p) => [p.id, p]))
    return rawGoals.map((g) => {
      const linkedAccIds = g.linkedAccountIds ?? []
      const linkedPortIds = g.linkedPortfolioIds ?? []
      const sources: GoalLinkedSource[] = []

      for (const accId of linkedAccIds) {
        const acc = accMap.get(accId)
        if (!acc) continue
        const balGbp = convertCurrency(acc.balance, acc.currency, 'GBP')
        sources.push({
          id: acc.id,
          kind: 'account',
          name: acc.name,
          valueGbp: acc.classification === 'liability' ? -balGbp : balGbp,
        })
      }
      for (const portId of linkedPortIds) {
        const port = portMap.get(portId)
        if (!port) continue
        const agg = allPortfolioValuesGbp.get(portId)
        sources.push({
          id: port.id,
          kind: 'portfolio',
          name: port.name,
          valueGbp: agg?.valueGbp ?? 0,
        })
      }

      const hasLinks = sources.length > 0
      const linkedSum = sources.reduce((s, item) => s + item.valueGbp, 0)
      const effectiveCurrentGbp = hasLinks ? Math.max(0, linkedSum) : g.currentGbp
      const computedLabel = hasLinks
        ? sources.map((s) => s.name).join(' + ')
        : g.linkedLabel || 'Manual'

      return {
        ...g,
        effectiveCurrentGbp,
        linkedLabel: computedLabel,
        linkedSources: sources,
      }
    })
  }, [rawGoals, nonBrokerageAccounts, portfolios, allPortfolioValuesGbp])

  const openQuickAdd = (initialMode: QuickAddMode = 'expense') => {
    setQuickAddMode(initialMode)
    setQuickAddOpen(true)
  }

  const closeQuickAdd = () => setQuickAddOpen(false)

  const addExpense: ArcaContextValue['addExpense'] = ({
    merchant,
    category,
    amount,
    isJoint,
    isRefund = false,
  }) => {
    const resolvedRefund = Boolean(isRefund) || amount < 0
    const signedAmount = resolvedRefund ? -Math.abs(amount) : Math.abs(amount)
    const amountGbp = convertCurrency(signedAmount, currency, 'GBP')
    const newItem: ExpenseItem = {
      id: `exp-${Date.now()}`,
      date: new Date().toISOString().slice(0, 10),
      month: new Date().toISOString().slice(0, 7),
      merchant: merchant.trim() || category,
      category,
      amountGbp,
      isJoint,
      isRefund: resolvedRefund,
      entryType: resolvedRefund ? 'credit' : 'expense',
      owner: 'me',
      ownerName: userName.split(/\s+/)[0] || 'You',
    }
    setExpenses((prev) => [newItem, ...prev])
    if (mode === 'live') {
      void trackAction(
        resolvedRefund ? 'Saving refund...' : 'Saving expense...',
        async () => {
          await apiFetch('/api/v1/expenses', {
            method: 'POST',
            body: JSON.stringify({
              merchant: newItem.merchant,
              category,
              amount: Number(signedAmount.toFixed(2)),
              currency,
              is_joint: isJoint,
              is_refund: resolvedRefund,
              entry_type: resolvedRefund ? 'credit' : 'expense',
            }),
          })
          await syncFromApi()
        },
        resolvedRefund ? 'Refund saved' : 'Expense saved',
      )
    } else {
      showToast('success', resolvedRefund ? 'Refund saved (demo)' : 'Expense saved (demo)')
    }
  }

  const updateExpense: ArcaContextValue['updateExpense'] = async (expenseId, patch) => {
    const resolvedRefundFromAmount =
      patch.amount !== undefined
        ? patch.isRefund !== undefined
          ? patch.isRefund
          : patch.amount < 0
        : patch.isRefund
    const signedPatchAmountGbp =
      patch.amount !== undefined
        ? convertCurrency(
            resolvedRefundFromAmount ? -Math.abs(patch.amount) : Math.abs(patch.amount),
            currency,
            'GBP',
          )
        : undefined
    setExpenses((prev) =>
      prev.map((e) => {
        if (e.id !== expenseId) return e
        let nextAmountGbp = e.amountGbp
        let nextIsRefund = Boolean(e.isRefund) || e.amountGbp < 0
        if (signedPatchAmountGbp !== undefined) {
          nextAmountGbp = signedPatchAmountGbp
          nextIsRefund = Boolean(resolvedRefundFromAmount)
        } else if (patch.isRefund !== undefined) {
          nextIsRefund = patch.isRefund
          nextAmountGbp = patch.isRefund ? -Math.abs(e.amountGbp) : Math.abs(e.amountGbp)
        }
        return {
          ...e,
          merchant: patch.merchant !== undefined ? patch.merchant.trim() : e.merchant,
          category: patch.category !== undefined ? patch.category : e.category,
          uncategorized:
            patch.category !== undefined
              ? patch.category.toLowerCase() === 'uncategorized'
              : e.uncategorized,
          amountGbp: nextAmountGbp,
          isRefund: nextIsRefund,
          entryType: nextIsRefund ? 'credit' : 'expense',
          isJoint: patch.isJoint !== undefined ? patch.isJoint : e.isJoint,
        }
      }),
    )
    if (mode === 'live') {
      await trackAction(
        'Updating expense...',
        async () => {
          const body: Record<string, unknown> = {}
          if (patch.merchant !== undefined) body.merchant = patch.merchant.trim()
          if (patch.category !== undefined) body.category = patch.category
          if (signedPatchAmountGbp !== undefined) {
            body.amount = Number(signedPatchAmountGbp.toFixed(2))
            body.is_refund = Boolean(resolvedRefundFromAmount)
            body.entry_type = resolvedRefundFromAmount ? 'credit' : 'expense'
          } else if (patch.isRefund !== undefined) {
            body.is_refund = patch.isRefund
            body.entry_type = patch.isRefund ? 'credit' : 'expense'
          }
          if (patch.isJoint !== undefined) body.is_joint = patch.isJoint
          await apiFetch(`/api/v1/expenses/${expenseId}`, {
            method: 'PATCH',
            body: JSON.stringify(body),
          })
        },
        'Expense updated',
      )
    } else {
      showToast('success', 'Expense updated')
    }
  }

  const deleteExpense: ArcaContextValue['deleteExpense'] = async (expenseId) => {
    setExpenses((prev) => prev.filter((e) => e.id !== expenseId))
    if (mode === 'live') {
      await trackAction(
        'Deleting expense...',
        async () => {
          await apiFetch(`/api/v1/expenses/${expenseId}`, { method: 'DELETE' })
        },
        'Expense deleted',
      )
    } else {
      showToast('info', 'Expense deleted')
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

  const createCategoryRule: ArcaContextValue['createCategoryRule'] = async (pattern, category) => {
    const cleanPattern = pattern.trim()
    const cleanCategory = category.trim()
    if (!cleanPattern || !cleanCategory) return
    if (mode === 'live') {
      await trackAction(
        'Saving regex rule...',
        async () => {
          const res = await apiFetch<{ id: string; recategorized?: number }>(
            '/api/v1/category-rules',
            {
              method: 'POST',
              body: JSON.stringify({ pattern: cleanPattern, category: cleanCategory }),
            },
          )
          await syncFromApi()
          const extra = res.recategorized ? ` · ${res.recategorized} auto-categorized` : ''
          showToast('success', `Saved rule /${cleanPattern}/${extra}`)
        },
      )
    } else {
      setRules((prev) => [
        { id: `r-${Date.now()}`, pattern: cleanPattern, category: cleanCategory, matches: 0 },
        ...prev,
      ])
      showToast('success', `Saved rule /${cleanPattern}/`)
    }
  }

  const deleteCategoryRule: ArcaContextValue['deleteCategoryRule'] = async (ruleId) => {
    setRules((prev) => prev.filter((r) => r.id !== ruleId))
    if (mode === 'live') {
      await trackAction(
        'Removing rule...',
        async () => {
          await apiFetch(`/api/v1/category-rules/${ruleId}`, { method: 'DELETE' })
        },
        'Rule removed',
      )
    } else {
      showToast('info', 'Rule removed')
    }
  }

  const saveBudget: ArcaContextValue['saveBudget'] = async (monthlyLimit, categoryLimits = {}) => {
    const limitGbp = convertCurrency(monthlyLimit, currency, 'GBP')
    const catGbp: Record<string, number> = {}
    for (const [k, v] of Object.entries(categoryLimits)) {
      if (v > 0) catGbp[k] = convertCurrency(v, currency, 'GBP')
    }
    setBudget({ monthlyLimitGbp: limitGbp, categoryLimitsGbp: catGbp })
    if (mode === 'live') {
      await trackAction(
        'Saving monthly budget...',
        async () => {
          await apiFetch('/api/v1/budgets', {
            method: 'PUT',
            body: JSON.stringify({
              monthly_limit: monthlyLimit,
              currency,
              category_limits: categoryLimits,
            }),
          })
        },
        'Budget saved',
      )
    } else {
      showToast('success', 'Budget saved (demo)')
    }
  }

  const uploadExpensesCsv = async (file: File, isJoint = false): Promise<string> => {
    if (mode === 'live') {
      return trackAction('Importing bank CSV...', async () => {
        const res = await apiUploadCsv<{
          imported: number
          uncategorized: number
          skipped_duplicates?: number
        }>(`/api/v1/expenses/upload?is_joint=${isJoint ? 'true' : 'false'}`, file)
        await syncFromApi()
        const dupNote = res.skipped_duplicates ? `, ${res.skipped_duplicates} duplicates skipped` : ''
        const msg = `Imported ${res.imported} expenses (${res.uncategorized} need triage${dupNote}).`
        showToast('success', msg)
        return msg
      })
    }
    const msg = `Demo mode: "${file.name}" parsed locally. Sign in on AWS to persist to DynamoDB.`
    showToast('info', msg)
    return msg
  }

  const previewExpensesCsv: ArcaContextValue['previewExpensesCsv'] = async (
    file,
    isJoint = false,
  ) => {
    if (mode === 'live') {
      return trackAction('Analyzing bank CSV...', async () => {
        return apiUploadCsv<ExpensePreviewResponse>(
          `/api/v1/expenses/preview?is_joint=${isJoint ? 'true' : 'false'}`,
          file,
        )
      })
    }
    return {
      detected_bank: 'Demo Bank CSV',
      total_rows: 1,
      duplicates_count: 0,
      transfers_count: 0,
      rows: [
        {
          row_id: 'demo-1',
          date: new Date().toISOString().slice(0, 10),
          month: new Date().toISOString().slice(0, 7),
          merchant: file.name.replace(/\.csv$/i, ''),
          amount: 25,
          amount_gbp: 25,
          currency: 'GBP',
          category: 'Shopping',
          uncategorized: false,
          is_joint: isJoint,
          is_duplicate: false,
          is_likely_transfer: false,
          selected: true,
        },
      ],
    }
  }

  const commitExpensesCsv: ArcaContextValue['commitExpensesCsv'] = async (items) => {
    if (mode === 'live') {
      return trackAction('Importing selected expenses...', async () => {
        const res = await apiFetch<{
          imported: number
          uncategorized: number
          skipped_duplicates?: number
        }>('/api/v1/expenses/commit', {
          method: 'POST',
          body: JSON.stringify({ items }),
        })
        await syncFromApi()
        const dupNote = res.skipped_duplicates ? `, ${res.skipped_duplicates} duplicates skipped` : ''
        const msg = `Imported ${res.imported} expenses (${res.uncategorized} need triage${dupNote}).`
        showToast('success', msg)
        return msg
      })
    }
    const msg = `Demo mode: imported ${items.length} expenses.`
    showToast('success', msg)
    return msg
  }

  const backfillNetWorthHistory: ArcaContextValue['backfillNetWorthHistory'] = async (
    months = 12,
  ) => {
    if (mode === 'live') {
      await trackAction(
        'Reconstructing 12M Net Worth history...',
        async () => {
          const res = await apiFetch<{ created_snapshots: number }>(
            `/api/v1/net-worth/backfill?months=${months}`,
            { method: 'POST' },
          )
          await syncFromApi()
          showToast('success', `Built ${res.created_snapshots} historical monthly snapshots`)
        },
      )
    } else {
      showToast('info', 'Demo mode already displays 12M Net Worth history')
    }
  }

  const uploadAccountStatementCsv: ArcaContextValue['uploadAccountStatementCsv'] = async (
    accountId,
    file,
    applyBalance = false,
  ) => {
    if (mode === 'live') {
      return trackAction('Importing bank statement...', async () => {
        const res = await apiUploadCsv<{
          imported: number
          skipped_duplicates: number
          interest_earned: number
          total_in: number
          total_out: number
          balance: number
        }>(
          `/api/v1/accounts/${accountId}/import/csv?apply_balance=${applyBalance ? 'true' : 'false'}`,
          file,
        )
        await syncFromApi()
        const intPart =
          res.interest_earned > 0 ? ` · £${res.interest_earned.toFixed(2)} interest` : ''
        const dupPart =
          res.skipped_duplicates > 0 ? ` (${res.skipped_duplicates} duplicates skipped)` : ''
        const msg = `Imported ${res.imported} statement entries${intPart}${dupPart}.`
        showToast('success', msg)
        return msg
      })
    }
    const msg = `Demo mode: "${file.name}" ready for HSBC / bank statement import when signed in.`
    showToast('info', msg)
    return msg
  }

  const uploadBrokerCsv = async (portfolioId: string, file: File): Promise<string> => {
    if (mode === 'live') {
      return trackAction('Merging broker CSV...', async () => {
        if (!portfolioId || portfolioId === 'all') {
          throw new Error('Select a target portfolio before uploading a broker CSV.')
        }
        const res = await apiUploadCsv<{ imported_transactions: number; holdings_count: number }>(
          `/api/v1/portfolios/${portfolioId}/import/csv`,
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
    const nowIso = new Date().toISOString()
    const isGold =
      input.accountClass === 'gold' && Boolean(input.commodityType) && (input.weightGrams ?? 0) > 0
    const unitPx =
      isGold && input.commodityType
        ? getCommodityUnitPrice(input.commodityType, input.currency, commodityPrices)
        : undefined
    const computedBal =
      isGold && unitPx !== undefined
        ? Number(((input.weightGrams ?? 0) * unitPx).toFixed(2))
        : input.balance
    const optimistic: AccountItem = {
      id: tempId,
      name: input.name.trim(),
      institution: input.institution.trim() || input.name.trim(),
      classification: input.classification,
      accountClass: input.accountClass,
      balance: computedBal,
      currency: input.currency,
      commodityType: input.commodityType,
      weightGrams: input.weightGrams,
      costBasis: input.costBasis,
      liveUnitPrice: unitPx,
      dayChangePct:
        isGold && input.commodityType ? commodityPrices[input.commodityType]?.dayChangePct : undefined,
      owner: 'me',
      ownerName: userName.split(/\s+/)[0] || 'You',
      updatedAt: nowIso,
      updatedLabel: isGold ? 'Live spot' : 'Updated today',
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
              balance: computedBal,
              currency: input.currency,
              ...(input.commodityType ? { commodity_type: input.commodityType } : {}),
              ...(input.weightGrams !== undefined ? { weight_grams: input.weightGrams } : {}),
              ...(input.costBasis !== undefined ? { cost_basis: input.costBasis } : {}),
            }),
          })
          setAccounts((prev) => [
            {
              ...optimistic,
              id: String(saved.id || tempId),
              balance: Number(saved.balance ?? computedBal),
              liveUnitPrice:
                saved.live_unit_price !== undefined ? Number(saved.live_unit_price) : unitPx,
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

  const updateAccount: ArcaContextValue['updateAccount'] = async (accountId, patch) => {
    const nowIso = new Date().toISOString()
    setAccounts((prev) =>
      prev.map((a) => {
        if (a.id !== accountId) return a
        const nextClass = patch.accountClass ?? a.accountClass
        const nextCurr = patch.currency ?? a.currency
        const nextCtype = patch.commodityType !== undefined ? patch.commodityType : a.commodityType
        const nextGrams = patch.weightGrams !== undefined ? patch.weightGrams : a.weightGrams
        const nextCost = patch.costBasis !== undefined ? patch.costBasis : a.costBasis
        const isGold = nextClass === 'gold' && Boolean(nextCtype) && (nextGrams ?? 0) > 0
        const unitPx =
          isGold && nextCtype
            ? getCommodityUnitPrice(nextCtype, nextCurr, commodityPrices)
            : a.liveUnitPrice
        const nextBal =
          isGold && unitPx !== undefined
            ? Number(((nextGrams ?? 0) * unitPx).toFixed(2))
            : (patch.balance ?? a.balance)
        return {
          ...a,
          ...(patch.name !== undefined ? { name: patch.name.trim() } : {}),
          ...(patch.institution !== undefined ? { institution: patch.institution.trim() } : {}),
          balance: nextBal,
          currency: nextCurr,
          accountClass: nextClass,
          commodityType: nextCtype,
          weightGrams: nextGrams,
          costBasis: nextCost,
          liveUnitPrice: unitPx,
          updatedAt: nowIso,
          updatedLabel: isGold ? 'Live spot' : 'Updated today',
        }
      }),
    )
    if (mode === 'live') {
      await trackAction(
        'Updating account...',
        async () => {
          await apiFetch(`/api/v1/accounts/${accountId}`, {
            method: 'PATCH',
            body: JSON.stringify({
              ...(patch.name !== undefined ? { name: patch.name.trim() } : {}),
              ...(patch.institution !== undefined ? { institution: patch.institution.trim() } : {}),
              ...(patch.balance !== undefined ? { balance: patch.balance } : {}),
              ...(patch.currency !== undefined ? { currency: patch.currency } : {}),
              ...(patch.accountClass !== undefined ? { account_class: patch.accountClass } : {}),
              ...(patch.commodityType !== undefined ? { commodity_type: patch.commodityType } : {}),
              ...(patch.weightGrams !== undefined ? { weight_grams: patch.weightGrams } : {}),
              ...(patch.costBasis !== undefined ? { cost_basis: patch.costBasis } : {}),
            }),
          })
        },
        'Account updated',
      )
    } else {
      showToast('success', 'Account updated')
    }
  }

  const updateAccountBalance: ArcaContextValue['updateAccountBalance'] = async (
    accountId,
    balance,
  ) => updateAccount(accountId, { balance })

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

  const loadAccountTransactions: ArcaContextValue['loadAccountTransactions'] = useCallback(
    async (accountId) => {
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
    },
    [mode, accountTxns],
  )

  const addAccountTransaction: ArcaContextValue['addAccountTransaction'] = async (
    accountId,
    input,
  ) => {
    const signed = input.type === 'income' ? Math.abs(input.amount) : -Math.abs(input.amount)
    const today = input.date || new Date().toISOString().slice(0, 10)
    const nowIso = new Date().toISOString()
    setAccounts((prev) =>
      prev.map((a) =>
        a.id === accountId
          ? {
              ...a,
              balance: Number((a.balance + signed).toFixed(2)),
              updatedAt: nowIso,
              updatedLabel: 'Updated today',
            }
          : a,
      ),
    )
    setAccountTxns((prev) => [
      {
        id: `at-${Date.now()}`,
        accountId,
        date: today,
        description: input.description.trim() || input.category,
        category: input.category,
        amount: signed,
        type: input.type,
      },
      ...prev,
    ])
    if (mode === 'live') {
      await trackAction(
        'Logging ledger entry...',
        async () => {
          await apiFetch(`/api/v1/accounts/${accountId}/transactions`, {
            method: 'POST',
            body: JSON.stringify({
              amount: Math.abs(input.amount),
              transaction_type: input.type,
              category: input.category,
              description: input.description.trim() || input.category,
              date: today,
            }),
          })
        },
        'Ledger entry saved',
      )
    } else {
      showToast('success', 'Ledger entry saved')
    }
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

  const upsertHolding: ArcaContextValue['upsertHolding'] = async (portfolioId, input) => {
    const tk = input.ticker.trim().toUpperCase()
    const market =
      input.market ?? (tk.endsWith('.L') ? 'UK' : tk.endsWith('.NS') ? 'IN' : 'US')
    if (mode === 'live') {
      await trackAction(
        `Saving ${tk}...`,
        async () => {
          await apiFetch(`/api/v1/portfolios/${portfolioId}/holdings`, {
            method: 'POST',
            body: JSON.stringify({
              ticker: tk,
              name: input.name?.trim() || tk,
              shares: input.shares,
              avg_cost: input.avgCost,
              currency: input.currency,
              market,
            }),
          })
          await syncFromApi()
        },
        `Saved ${tk} holding`,
      )
    } else {
      setHoldings((prev) => {
        const rest = prev.filter((h) => !(h.portfolioId === portfolioId && h.ticker === tk))
        return [
          {
            id: `${portfolioId}_${tk}`,
            portfolioId,
            ticker: tk,
            name: input.name?.trim() || tk,
            market,
            shares: input.shares,
            avgCost: input.avgCost,
            price: input.avgCost,
            currency: input.currency,
            dayChangePct: 0,
            sector: 'Equity',
          },
          ...rest,
        ]
      })
      showToast('success', `Saved ${tk} holding (demo)`)
    }
  }

  const deleteHolding: ArcaContextValue['deleteHolding'] = async (portfolioId, ticker) => {
    const tk = ticker.toUpperCase()
    setHoldings((prev) => prev.filter((h) => !(h.portfolioId === portfolioId && h.ticker === tk)))
    if (mode === 'live') {
      await trackAction(
        `Removing ${tk}...`,
        async () => {
          await apiFetch(`/api/v1/portfolios/${portfolioId}/holdings/${encodeURIComponent(tk)}`, {
            method: 'DELETE',
          })
        },
        `Removed ${tk}`,
      )
    } else {
      showToast('info', `Removed ${tk}`)
    }
  }

  const recordManualTrade: ArcaContextValue['recordManualTrade'] = async (portfolioId, input) => {
    if (mode === 'live') {
      await trackAction(
        'Recording trade...',
        async () => {
          await apiFetch(`/api/v1/portfolios/${portfolioId}/trades`, {
            method: 'POST',
            body: JSON.stringify({
              action: input.action,
              ticker: (input.ticker || '').trim().toUpperCase(),
              name: input.name?.trim() || '',
              shares: input.shares ?? 0,
              price: input.price ?? 0,
              total: input.total ?? 0,
              currency: input.currency,
              executed_at: input.executedAt || new Date().toISOString().slice(0, 10),
            }),
          })
          await syncFromApi()
        },
        `Recorded ${input.action.toUpperCase()} trade`,
      )
    } else {
      showToast('success', `Recorded ${input.action.toUpperCase()} (demo)`)
    }
  }

  const createGoal: ArcaContextValue['createGoal'] = async (input) => {
    const tempId = `goal-${Date.now()}`
    const targetGbp = convertCurrency(input.targetAmount, currency, 'GBP')
    const currentGbp = convertCurrency(input.currentAmount, currency, 'GBP')
    const monthlyGbp = convertCurrency(input.monthlyContribution ?? 0, currency, 'GBP')
    const optimistic: FinancialGoal = {
      id: tempId,
      title: input.title.trim(),
      category: input.category,
      targetGbp,
      currentGbp,
      targetDate: input.targetDate,
      linkedLabel: input.linkedLabel.trim() || 'Manual',
      linkedAccountIds: input.linkedAccountIds ?? [],
      linkedPortfolioIds: input.linkedPortfolioIds ?? [],
      isShared: input.isShared ?? true,
      monthlyContributionGbp: monthlyGbp,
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
              linked_account_ids: input.linkedAccountIds ?? [],
              linked_portfolio_ids: input.linkedPortfolioIds ?? [],
              is_shared: input.isShared ?? true,
              monthly_contribution: input.monthlyContribution ?? 0,
            }),
          })
          setRawGoals((prev) => [{ ...optimistic, id: String(saved.id || tempId) }, ...prev])
        },
        `Created goal "${optimistic.title}"`,
      )
    } else {
      setRawGoals((prev) => [optimistic, ...prev])
      showToast('success', `Created goal "${optimistic.title}"`)
    }
  }

  const updateGoal: ArcaContextValue['updateGoal'] = async (goalId, patch) => {
    setRawGoals((prev) =>
      prev.map((g) =>
        g.id === goalId
          ? {
              ...g,
              ...(patch.title !== undefined ? { title: patch.title.trim() } : {}),
              ...(patch.category !== undefined ? { category: patch.category } : {}),
              ...(patch.targetAmount !== undefined
                ? { targetGbp: convertCurrency(patch.targetAmount, currency, 'GBP') }
                : {}),
              ...(patch.currentAmount !== undefined
                ? { currentGbp: convertCurrency(patch.currentAmount, currency, 'GBP') }
                : {}),
              ...(patch.targetDate !== undefined ? { targetDate: patch.targetDate } : {}),
              ...(patch.linkedLabel !== undefined ? { linkedLabel: patch.linkedLabel } : {}),
              ...(patch.linkedAccountIds !== undefined
                ? { linkedAccountIds: patch.linkedAccountIds }
                : {}),
              ...(patch.linkedPortfolioIds !== undefined
                ? { linkedPortfolioIds: patch.linkedPortfolioIds }
                : {}),
              ...(patch.isShared !== undefined ? { isShared: patch.isShared } : {}),
              ...(patch.monthlyContribution !== undefined
                ? { monthlyContributionGbp: convertCurrency(patch.monthlyContribution, currency, 'GBP') }
                : {}),
            }
          : g,
      ),
    )
    if (mode === 'live') {
      await trackAction(
        'Updating goal...',
        async () => {
          await apiFetch(`/api/v1/goals/${goalId}`, {
            method: 'PATCH',
            body: JSON.stringify({
              currency,
              ...(patch.title !== undefined ? { title: patch.title.trim() } : {}),
              ...(patch.category !== undefined ? { category: patch.category } : {}),
              ...(patch.targetAmount !== undefined ? { target_amount: patch.targetAmount } : {}),
              ...(patch.currentAmount !== undefined ? { current_amount: patch.currentAmount } : {}),
              ...(patch.targetDate !== undefined ? { target_date: patch.targetDate } : {}),
              ...(patch.linkedLabel !== undefined ? { linked_label: patch.linkedLabel } : {}),
              ...(patch.linkedAccountIds !== undefined
                ? { linked_account_ids: patch.linkedAccountIds }
                : {}),
              ...(patch.linkedPortfolioIds !== undefined
                ? { linked_portfolio_ids: patch.linkedPortfolioIds }
                : {}),
              ...(patch.isShared !== undefined ? { is_shared: patch.isShared } : {}),
              ...(patch.monthlyContribution !== undefined
                ? { monthly_contribution: patch.monthlyContribution }
                : {}),
            }),
          })
        },
        'Goal updated',
      )
    } else {
      showToast('success', 'Goal updated')
    }
  }

  const deleteGoal: ArcaContextValue['deleteGoal'] = async (goalId) => {
    setRawGoals((prev) => prev.filter((g) => g.id !== goalId))
    if (mode === 'live') {
      await trackAction(
        'Deleting goal...',
        async () => {
          await apiFetch(`/api/v1/goals/${goalId}`, { method: 'DELETE' })
        },
        'Goal deleted',
      )
    } else {
      showToast('info', 'Goal deleted')
    }
  }

  const addTransfer: ArcaContextValue['addTransfer'] = ({ fromId, toId, amount, note }) => {
    if (fromId === toId || amount <= 0) return
    const fromAcc = accounts.find((a) => a.id === fromId)
    const toAcc = accounts.find((a) => a.id === toId)
    if (!fromAcc || !toAcc) return

    const debitFrom = convertCurrency(amount, currency, fromAcc.currency)
    const creditTo = convertCurrency(amount, currency, toAcc.currency)
    const nowIso = new Date().toISOString()

    setAccounts((prev) =>
      prev.map((a) => {
        if (a.id === fromId) {
          return {
            ...a,
            balance: Math.max(0, a.balance - debitFrom),
            updatedAt: nowIso,
            updatedLabel: 'Updated today',
          }
        }
        if (a.id === toId) {
          const delta = a.classification === 'liability' ? -creditTo : creditTo
          return {
            ...a,
            balance: Math.max(0, a.balance + delta),
            updatedAt: nowIso,
            updatedLabel: 'Updated today',
          }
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
    setRawGoals((prev) =>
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
          if (id === 'nightly_snapshot' || id === 'monthly_digest' || id === 'fx_quote_cache') {
            await syncFromApi()
          }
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

  const joinHousehold = async (inviteCode: string): Promise<void> => {
    const code = inviteCode.trim().toUpperCase()
    if (!code) return
    if (mode === 'live') {
      await trackAction(
        'Joining household...',
        async () => {
          await apiFetch('/api/v1/household/join', {
            method: 'POST',
            body: JSON.stringify({ invite_code: code }),
          })
          await syncFromApi()
        },
        'Joined linked household!',
      )
    } else {
      showToast('info', 'Demo mode: sign in on AWS to join a live household.')
    }
  }

  const loadBrain = useCallback(async (): Promise<void> => {
    if (mode !== 'live') {
      return
    }
    setBrainLoading(true)
    try {
      const [itemsRes, briefRes] = await Promise.all([
        apiFetch<{ count: number; items: RawBrainItem[] }>(
          `/api/v1/brain/items?scope=${encodeURIComponent(scope)}&limit=200`,
        ),
        apiFetch<{ workout_stats?: BrainWorkoutStats }>(
          `/api/v1/brain/briefing?scope=${encodeURIComponent(scope)}`,
        ),
      ])
      const mapped = (itemsRes.items || []).map(mapRawBrainItem)
      setBrainItems(mapped)
      setBrainWorkoutStats(briefRes.workout_stats ?? computeDemoWorkoutStats(mapped))
      setBrainStatsScope(scope)
    } catch (err) {
      showToast('error', err instanceof Error ? err.message : 'Failed to load Second Brain')
    } finally {
      setBrainLoading(false)
    }
  }, [mode, scope, showToast])

  useEffect(() => {
    if (mode === 'live' && authenticated && activeTab === 'brain') {
      void loadBrain()
    }
    // Only refetch automatically on tab switch, scope change, or auth mode change
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, authenticated, activeTab, scope])

  const loadDocuments = useCallback(async () => {
    if (mode !== 'live') return
    setDocumentsLoading(true)
    try {
      const res = await apiFetch<{ items: RawDocumentItem[] }>(
        '/api/v1/documents?include_expired=true&limit=200',
      )
      setDocuments((res.items || []).map(mapRawDocument))
    } catch (err) {
      showToast('error', err instanceof Error ? err.message : 'Failed to load documents')
    } finally {
      setDocumentsLoading(false)
    }
  }, [mode, showToast])

  useEffect(() => {
    if (mode === 'live' && authenticated && activeTab === 'documents') {
      void loadDocuments()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, authenticated, activeTab])

  const openDocumentInspector = useCallback(
    (docId: string) => {
      setSelectedDocumentId(docId)
      if (activeTab !== 'documents') {
        setActiveTab('documents')
      }
      if (typeof window !== 'undefined' && window.history?.replaceState) {
        try {
          const url = new URL(window.location.href)
          url.searchParams.set('tab', 'documents')
          url.searchParams.set('doc', docId)
          window.history.replaceState(window.history.state, '', url.toString())
        } catch {
          // ignore
        }
      }
    },
    [activeTab, setActiveTab],
  )

  const closeDocumentInspector = useCallback(() => {
    setSelectedDocumentId(null)
    if (typeof window !== 'undefined' && window.history?.replaceState) {
      try {
        const url = new URL(window.location.href)
        url.searchParams.delete('doc')
        window.history.replaceState(window.history.state, '', url.toString())
      } catch {
        // ignore
      }
    }
  }, [])

  const searchDocuments = useCallback(
    async (query: string): Promise<DocumentItem[]> => {
      const cleaned = query.trim()
      if (mode === 'live') {
        try {
          const params = new URLSearchParams({
            include_expired: 'true',
            limit: '30',
          })
          if (cleaned) params.set('q', cleaned)
          const res = await apiFetch<{ items: RawDocumentItem[] }>(
            `/api/v1/documents?${params.toString()}`,
          )
          const mapped = (res.items || []).map(mapRawDocument)
          if (!cleaned) setDocuments(mapped)
          return mapped
        } catch {
          return documents
        }
      }
      if (!cleaned) return documents.filter((d) => d.lifecycle !== 'archived')
      return documents
        .filter((d) => d.lifecycle !== 'archived')
        .map((d) => ({ doc: d, score: scoreDemoDocument(d, cleaned) }))
        .filter((row) => row.score > 0)
        .sort((a, b) => b.score - a.score)
        .map((row) => row.doc)
    },
    [mode, documents],
  )

  const uploadDocument = async (
    file: File,
    opts?: DocumentUploadOptions,
  ): Promise<DocumentItem | null> => {
    if (mode === 'live') {
      return trackAction(
        `Uploading & extracting ${file.name}...`,
        async () => {
          const meta: Record<string, unknown> = {}
          if (opts?.owner) meta.owner = opts.owner
          if (opts?.category) meta.category = opts.category
          if (opts?.taxYear) meta.tax_year = opts.taxYear
          if (opts?.sensitivity) meta.sensitivity = opts.sensitivity
          if (opts?.packets) meta.packets = opts.packets
          const raw = await apiUploadDocument<RawDocumentItem>(
            file,
            meta,
            opts?.autoExtract ?? true,
          )
          const mapped = mapRawDocument(raw)
          setDocuments((prev) => [mapped, ...prev.filter((d) => d.id !== mapped.id)])
          return mapped
        },
        `${file.name} uploaded to Verify Queue`,
      )
    }

    // Demo mode heuristic extraction + local blob preview URL
    const id = `doc_demo_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`
    const lower = file.name.toLowerCase()
    const inferredOwner =
      opts?.owner ||
      (lower.includes('papa') || lower.includes('ram')
        ? 'Ram Khandelwal'
        : lower.includes('mom') || lower.includes('anuradha')
          ? 'Anuradha Khandelwal'
          : lower.includes('saumya')
            ? 'Saumya'
            : lower.includes('hardik')
              ? 'Hardik'
              : 'Household')
    const inferredCategory =
      opts?.category ||
      (lower.includes('sonet') || lower.includes('car') || lower.includes('vehicle')
        ? 'Vehicles'
        : lower.includes('visa') || lower.includes('evisa') || lower.includes('ilr')
          ? 'Immigration & Visas'
          : lower.includes('itr') || lower.includes('tax') || lower.includes('p60')
            ? 'Tax & ITR'
            : lower.includes('passport') || lower.includes('pan') || lower.includes('aadhaar')
              ? 'Identity & Cards'
              : lower.includes('health') || lower.includes('medical')
                ? 'Health'
                : 'Other')
    const stem = file.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ').trim()
    const previewUrl =
      typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function'
        ? URL.createObjectURL(file)
        : null
    const nowIso = new Date().toISOString()
    const created: DocumentItem = {
      id,
      ownerId: 'demo-user',
      title: stem ? stem.replace(/\b\w/g, (c) => c.toUpperCase()) : file.name,
      owner: inferredOwner,
      category: inferredCategory,
      taxYear: opts?.taxYear || 'Evergreen',
      lifecycle: 'active',
      issuer: '',
      issueDate: null,
      expiryDate: null,
      daysRemaining: null,
      packets: opts?.packets || [],
      facts: {
        source_file: file.name,
      },
      summary: `Auto-extracted draft for ${file.name}. Confirm facts and click Verify & Index.`,
      searchKeywords: stem
        .toLowerCase()
        .split(/\s+/)
        .filter((w) => w.length >= 2),
      s3Key: `docs/demo-hh/${id}/${file.name}`,
      filename: file.name,
      mimeType: file.type || 'application/pdf',
      sizeBytes: file.size,
      sensitivity: opts?.sensitivity || 'mcp_readable',
      pinnedWallet: false,
      verified: false,
      extractionStatus: 'extracted',
      extractionProvider: 'heuristic',
      previewUrl,
      downloadUrl: previewUrl,
      createdAt: nowIso,
      updatedAt: nowIso,
    }
    setDocuments((prev) => [created, ...prev])
    showToast('success', `${file.name} added to Verify Queue`)
    return created
  }

  const updateDocument = async (
    docId: string,
    patch: DocumentPatchInput,
  ): Promise<DocumentItem | null> => {
    if (mode === 'live') {
      return trackAction(
        'Saving document...',
        async () => {
          const body: Record<string, unknown> = {}
          if (patch.title !== undefined) body.title = patch.title
          if (patch.owner !== undefined) body.owner = patch.owner
          if (patch.category !== undefined) body.category = patch.category
          if (patch.taxYear !== undefined) body.tax_year = patch.taxYear
          if (patch.lifecycle !== undefined) body.lifecycle = patch.lifecycle
          if (patch.issuer !== undefined) body.issuer = patch.issuer
          if (patch.issueDate !== undefined) body.issue_date = patch.issueDate ?? ''
          if (patch.expiryDate !== undefined) body.expiry_date = patch.expiryDate ?? ''
          if (patch.packets !== undefined) body.packets = patch.packets
          if (patch.facts !== undefined) body.facts = patch.facts
          if (patch.replaceFacts !== undefined) body.replace_facts = patch.replaceFacts
          if (patch.summary !== undefined) body.summary = patch.summary
          if (patch.searchKeywords !== undefined) body.search_keywords = patch.searchKeywords
          if (patch.sensitivity !== undefined) body.sensitivity = patch.sensitivity
          if (patch.pinnedWallet !== undefined) body.pinned_wallet = patch.pinnedWallet
          if (patch.verified !== undefined) body.verified = patch.verified
          const raw = await apiFetch<RawDocumentItem>(
            `/api/v1/documents/${encodeURIComponent(docId)}`,
            { method: 'PATCH', body: JSON.stringify(body) },
          )
          const mapped = mapRawDocument(raw)
          setDocuments((prev) => prev.map((d) => (d.id === docId ? mapped : d)))
          return mapped
        },
        patch.verified ? 'Document verified & indexed' : 'Document saved',
      )
    }

    let updatedDoc: DocumentItem | null = null
    setDocuments((prev) =>
      prev.map((d) => {
        if (d.id !== docId) return d
        const nextExpiry = patch.expiryDate !== undefined ? patch.expiryDate : d.expiryDate
        const nextStoredLc = patch.lifecycle !== undefined ? patch.lifecycle : d.lifecycle
        const { lifecycle, daysRemaining } = computeDocumentLifecycle(nextExpiry, nextStoredLc)
        const nextFacts =
          patch.facts !== undefined
            ? patch.replaceFacts
              ? { ...patch.facts }
              : { ...d.facts, ...patch.facts }
            : d.facts
        updatedDoc = {
          ...d,
          title: patch.title ?? d.title,
          owner: patch.owner ?? d.owner,
          category: patch.category ?? d.category,
          taxYear: patch.taxYear ?? d.taxYear,
          lifecycle,
          daysRemaining,
          issuer: patch.issuer !== undefined ? patch.issuer : d.issuer,
          issueDate: patch.issueDate !== undefined ? patch.issueDate : d.issueDate,
          expiryDate: nextExpiry,
          packets: patch.packets ?? d.packets,
          facts: nextFacts,
          summary: patch.summary !== undefined ? patch.summary : d.summary,
          searchKeywords: patch.searchKeywords ?? d.searchKeywords,
          sensitivity: patch.sensitivity ?? d.sensitivity,
          pinnedWallet: patch.pinnedWallet ?? d.pinnedWallet,
          verified: patch.verified ?? d.verified,
          updatedAt: new Date().toISOString(),
        }
        return updatedDoc
      }),
    )
    showToast('success', patch.verified ? 'Document verified & indexed' : 'Document updated')
    return updatedDoc
  }

  const deleteDocument = async (docId: string): Promise<void> => {
    if (mode === 'live') {
      await trackAction(
        'Deleting document...',
        async () => {
          await apiFetch(`/api/v1/documents/${encodeURIComponent(docId)}`, { method: 'DELETE' })
          setDocuments((prev) => prev.filter((d) => d.id !== docId))
        },
        'Document deleted',
      )
    } else {
      setDocuments((prev) => prev.filter((d) => d.id !== docId))
      showToast('info', 'Document deleted')
    }
    if (selectedDocumentId === docId) {
      closeDocumentInspector()
    }
  }

  const reextractDocument = async (
    docId: string,
    forceOverwrite = false,
  ): Promise<DocumentItem | null> => {
    if (mode === 'live') {
      return trackAction(
        'Re-extracting document facts...',
        async () => {
          const raw = await apiFetch<RawDocumentItem>(
            `/api/v1/documents/${encodeURIComponent(docId)}/extract`,
            { method: 'POST', body: JSON.stringify({ force_overwrite: forceOverwrite }) },
          )
          const mapped = mapRawDocument(raw)
          setDocuments((prev) => prev.map((d) => (d.id === docId ? mapped : d)))
          return mapped
        },
        'Extraction refreshed',
      )
    }
    showToast('info', 'Re-extraction complete (demo mode)')
    return documents.find((d) => d.id === docId) ?? null
  }

  const upsertBrainItem = async (input: BrainUpsertInput): Promise<BrainItem | null> => {
    const title = input.title.trim()
    if (!title) return null
    if (mode === 'live') {
      return trackAction(
        input.id ? 'Updating Brain entry...' : 'Saving to Brain...',
        async () => {
          const saved = await apiFetch<RawBrainItem>('/api/v1/brain/items', {
            method: 'POST',
            body: JSON.stringify({
              id: input.id,
              type: input.type,
              title,
              content: input.content ?? '',
              status: input.status,
              date: input.date ?? undefined,
              pinned: Boolean(input.pinned),
              tags: input.tags ?? [],
              search_keywords: input.searchKeywords ?? [],
              visibility: input.visibility ?? 'solo',
              source: 'web',
              metadata: input.metadata ?? {},
            }),
          })
          const mapped = mapRawBrainItem(saved)
          setBrainItems((prev) => {
            const exists = prev.some((i) => i.id === mapped.id)
            const next = exists ? prev.map((i) => (i.id === mapped.id ? mapped : i)) : [mapped, ...prev]
            setBrainWorkoutStats(computeDemoWorkoutStats(next))
            return next
          })
          return mapped
        },
        input.id ? 'Updated Brain entry' : 'Saved to Second Brain',
      )
    }

    const nowIso = new Date().toISOString()
    const itemId = input.id || `br_local_${Date.now().toString(36)}`
    const nextItem: BrainItem = {
      id: itemId,
      type: input.type,
      title,
      content: input.content ?? '',
      status: input.status || (input.type === 'todo' ? 'open' : 'active'),
      date: input.date ?? (input.type === 'workout' ? nowIso.slice(0, 10) : null),
      pinned: Boolean(input.pinned),
      tags: (input.tags ?? []).map((t) => t.trim().toLowerCase()).filter(Boolean),
      searchKeywords: (input.searchKeywords ?? []).map((k) => k.trim().toLowerCase()).filter(Boolean),
      visibility: input.visibility ?? 'solo',
      source: 'web',
      metadata: input.metadata ?? {},
      createdAt: nowIso,
      updatedAt: nowIso,
    }
    setBrainItems((prev) => {
      const exists = prev.some((i) => i.id === itemId)
      const next = exists ? prev.map((i) => (i.id === itemId ? nextItem : i)) : [nextItem, ...prev]
      setBrainWorkoutStats(computeDemoWorkoutStats(next))
      return next
    })
    showToast('success', input.id ? 'Updated Brain entry' : 'Saved to Second Brain')
    return nextItem
  }

  const patchBrainItem = async (itemId: string, patch: BrainPatchInput): Promise<void> => {
    if (mode === 'live') {
      await trackAction(
        'Updating Brain entry...',
        async () => {
          const body: Record<string, unknown> = {}
          if (patch.type !== undefined) body.type = patch.type
          if (patch.title !== undefined) body.title = patch.title
          if (patch.content !== undefined) body.content = patch.content
          if (patch.status !== undefined) body.status = patch.status
          if (patch.date !== undefined) body.date = patch.date
          if (patch.pinned !== undefined) body.pinned = patch.pinned
          if (patch.tags !== undefined) body.tags = patch.tags
          if (patch.searchKeywords !== undefined) body.search_keywords = patch.searchKeywords
          if (patch.visibility !== undefined) body.visibility = patch.visibility
          if (patch.metadata !== undefined) body.metadata = patch.metadata

          const updated = await apiFetch<RawBrainItem & { next_occurrence?: RawBrainItem }>(
            `/api/v1/brain/items/${itemId}`,
            {
              method: 'PATCH',
              body: JSON.stringify(body),
            },
          )
          const mapped = mapRawBrainItem(updated)
          const spawned = updated.next_occurrence ? mapRawBrainItem(updated.next_occurrence) : null
          setBrainItems((prev) => {
            const base = prev.map((i) => (i.id === mapped.id ? mapped : i))
            const next = spawned ? [spawned, ...base] : base
            setBrainWorkoutStats(computeDemoWorkoutStats(next))
            return next
          })
          if (spawned) {
            showToast('success', `Completed! Next scheduled for ${spawned.date ?? 'upcoming'}`)
          }
        },
        'Saved',
      )
      return
    }

    let spawnedDemo: BrainItem | null = null
    setBrainItems((prev) => {
      const target = prev.find((i) => i.id === itemId)
      const next = prev.map((i) => {
        if (i.id !== itemId) return i
        return {
          ...i,
          ...patch,
          tags: patch.tags ?? i.tags,
          searchKeywords: patch.searchKeywords ?? i.searchKeywords,
          metadata: patch.metadata ? { ...i.metadata, ...patch.metadata } : i.metadata,
          updatedAt: new Date().toISOString(),
        }
      })
      if (
        target &&
        target.type === 'todo' &&
        target.status !== 'done' &&
        patch.status === 'done' &&
        typeof target.metadata?.recurrence === 'string' &&
        target.metadata.recurrence
      ) {
        const rec = target.metadata.recurrence
        const base = new Date(`${target.date || new Date().toISOString().slice(0, 10)}T00:00:00Z`)
        if (rec === 'daily') base.setUTCDate(base.getUTCDate() + 1)
        else if (rec === 'weekly') base.setUTCDate(base.getUTCDate() + 7)
        else if (rec === 'monthly') base.setUTCMonth(base.getUTCMonth() + 1)
        spawnedDemo = {
          ...target,
          id: `br_local_${Date.now().toString(36)}`,
          status: 'open',
          date: base.toISOString().slice(0, 10),
          createdAt: new Date().toISOString(),
          updatedAt: new Date().toISOString(),
        }
        next.unshift(spawnedDemo)
      }
      setBrainWorkoutStats(computeDemoWorkoutStats(next))
      return next
    })
    if (spawnedDemo) {
      showToast('success', `Completed! Next scheduled for ${(spawnedDemo as BrainItem).date}`)
    }
  }

  const deleteBrainItem = async (itemId: string): Promise<void> => {
    if (mode === 'live') {
      await trackAction(
        'Deleting Brain entry...',
        async () => {
          await apiFetch(`/api/v1/brain/items/${itemId}`, { method: 'DELETE' })
          setBrainItems((prev) => {
            const next = prev.filter((i) => i.id !== itemId)
            setBrainWorkoutStats(computeDemoWorkoutStats(next))
            return next
          })
        },
        'Deleted from Brain',
      )
      return
    }

    setBrainItems((prev) => {
      const next = prev.filter((i) => i.id !== itemId)
      setBrainWorkoutStats(computeDemoWorkoutStats(next))
      return next
    })
    showToast('success', 'Deleted from Brain')
  }

  const availableCategories = useMemo(() => {
    const counts = new Map<string, number>()
    for (const e of expenses) {
      const cat = e.category.trim()
      if (!cat || cat.toLowerCase() === 'uncategorized') continue
      counts.set(cat, (counts.get(cat) ?? 0) + 1)
    }
    for (const r of rules) {
      const cat = r.category.trim()
      if (!cat || cat.toLowerCase() === 'uncategorized') continue
      if (!counts.has(cat)) counts.set(cat, 0)
    }
    const defaults = [
      'Groceries',
      'Outing',
      'Travel',
      'Utilities',
      'Shopping',
      'Rent',
      'Dining',
      'Transport',
      'Subscriptions',
      'Health',
      'Personal',
    ]
    for (const d of defaults) {
      if (!counts.has(d)) counts.set(d, -1)
    }
    return [...counts.entries()]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .map(([cat]) => cat)
  }, [expenses, rules])

  const scopedBrainItems = useMemo(() => {
    if (scope === 'household') return brainItems
    if (mode === 'live') {
      return brainItems.filter((i) => !i.ownerId || !userId || i.ownerId === userId)
    }
    return brainItems.filter((i) => i.visibility === 'solo')
  }, [brainItems, mode, scope, userId])

  const scopedBrainWorkoutStats = useMemo(() => {
    if (mode !== 'live') {
      return computeDemoWorkoutStats(scopedBrainItems)
    }
    if (brainStatsScope && brainStatsScope !== scope) {
      return computeDemoWorkoutStats(scopedBrainItems)
    }
    return brainWorkoutStats
  }, [mode, scopedBrainItems, brainStatsScope, scope, brainWorkoutStats])

  const loadGoalMap = useCallback(async (): Promise<void> => {
    if (mode !== 'live') return
    setGoalMapLoading(true)
    try {
      const res = await apiFetch<RawGoalMapResponse>(
        `/api/v1/goal-map?scope=${encodeURIComponent(scope)}&currency=${encodeURIComponent(currency)}&lens=${encodeURIComponent(goalMapLens)}`,
      )
      setLiveGoalMap(mapRawGoalMapGraph(res, scope, currency, goalMapLens))
    } catch (err) {
      showToast('error', err instanceof Error ? err.message : 'Failed to load Goal Mind Map')
    } finally {
      setGoalMapLoading(false)
    }
  }, [mode, scope, currency, goalMapLens, showToast])

  const loadFocusTelemetry = useCallback(async (): Promise<void> => {
    if (mode !== 'live') return
    setFocusLoading(true)
    try {
      const [telRes, sprintsRes] = await Promise.all([
        apiFetch<RawFocusTelemetryResponse>(
          `/api/v1/focus/telemetry?days=14&scope=${encodeURIComponent(scope)}`,
        ),
        apiFetch<{ count?: number; items?: RawFocusSprint[] }>(
          `/api/v1/focus/sprints?days=14&scope=${encodeURIComponent(scope)}`,
        ),
      ])
      setLiveFocusTelemetry(mapRawFocusTelemetry(telRes, scope))
      setLiveFocusSprints(
        Array.isArray(sprintsRes.items) ? sprintsRes.items.map(mapRawFocusSprint) : [],
      )
    } catch (err) {
      showToast('error', err instanceof Error ? err.message : 'Failed to load focus telemetry')
    } finally {
      setFocusLoading(false)
    }
  }, [mode, scope, showToast])

  const loadAlignmentAudit = useCallback(async (): Promise<void> => {
    if (mode !== 'live') return
    setAlignmentLoading(true)
    try {
      const res = await apiFetch<Record<string, unknown>>(
        `/api/v1/goal-map/alignment-audit?scope=${encodeURIComponent(scope)}&currency=${encodeURIComponent(currency)}`,
      )
      setLiveAlignmentAudit(mapRawAlignmentAudit(res, scope, currency))
    } catch (err) {
      showToast('error', err instanceof Error ? err.message : 'Failed to load alignment audit')
    } finally {
      setAlignmentLoading(false)
    }
  }, [mode, scope, currency, showToast])

  const loadExecutiveReviews = useCallback(async (): Promise<void> => {
    if (mode !== 'live') return
    try {
      const res = await apiFetch<{ items?: Array<Record<string, unknown>> }>(
        `/api/v1/goal-map/reviews?scope=${encodeURIComponent(scope)}&limit=12`,
      )
      setLiveExecutiveReviews(
        Array.isArray(res.items) ? res.items.map(mapRawExecutiveReview) : [],
      )
    } catch {
      // Non-blocking background load
    }
  }, [mode, scope])

  useEffect(() => {
    if (mode === 'live' && authenticated && activeTab === 'brain' && brainSubTab === 'goal_map') {
      void loadGoalMap()
      void loadFocusTelemetry()
      void loadAlignmentAudit()
      void loadExecutiveReviews()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, authenticated, activeTab, brainSubTab, scope, currency, goalMapLens])

  const focusSprints = useMemo<FocusSprint[]>(
    () => (mode === 'live' ? liveFocusSprints : demoFocusSprints),
    [mode, liveFocusSprints, demoFocusSprints],
  )

  const focusTelemetry = useMemo<FocusTelemetry>(() => {
    if (mode === 'live') return liveFocusTelemetry
    return computeDemoFocusTelemetry({
      sprints: demoFocusSprints,
      nodes: demoGoalNodes,
      brainItems: scopedBrainItems,
      scope,
    })
  }, [mode, liveFocusTelemetry, demoFocusSprints, demoGoalNodes, scopedBrainItems, scope])

  const goalMap = useMemo<GoalMapGraph>(() => {
    if (mode === 'live') return liveGoalMap
    return resolveDemoGoalMap({
      rawNodes: demoGoalNodes,
      scope,
      currency,
      lens: goalMapLens,
      goals,
      accounts: scopedAccounts,
      portfolios: scope === 'household' ? portfolios : portfolios.filter((p) => p.owner === 'me'),
      portfolioValuesGbp: allPortfolioValuesGbp,
      netWorthInCurrency,
      brainItems: scopedBrainItems,
      workoutStats: scopedBrainWorkoutStats,
    })
  }, [
    mode,
    liveGoalMap,
    demoGoalNodes,
    scope,
    currency,
    goalMapLens,
    goals,
    scopedAccounts,
    portfolios,
    allPortfolioValuesGbp,
    netWorthInCurrency,
    scopedBrainItems,
    scopedBrainWorkoutStats,
  ])

  const alignmentAudit = useMemo<GoalAlignmentAudit>(() => {
    if (mode === 'live') return liveAlignmentAudit
    return computeDemoAlignmentAudit({
      graph: goalMap,
      allRawNodes: demoGoalNodes,
      brainItems: scopedBrainItems,
      tradeOffHistory: demoTradeOffHistory,
      latestSweep: demoLatestSweep,
      scope,
      currency,
    })
  }, [
    mode,
    liveAlignmentAudit,
    goalMap,
    demoGoalNodes,
    scopedBrainItems,
    demoTradeOffHistory,
    demoLatestSweep,
    scope,
    currency,
  ])

  const executiveReviews = useMemo<ExecutiveReviewMemo[]>(
    () => (mode === 'live' ? liveExecutiveReviews : demoExecutiveReviews),
    [mode, liveExecutiveReviews, demoExecutiveReviews],
  )

  const upsertGoalNode = async (input: GoalNodeUpsertInput): Promise<GoalMapNode | null> => {
    const title = input.title.trim()
    if (!title) return null
    if (mode === 'live') {
      return trackAction(
        input.id ? 'Updating goal node...' : 'Adding goal node...',
        async () => {
          const saved = await apiFetch<RawGoalMapNode>(
            `/api/v1/goal-map/nodes?currency=${encodeURIComponent(currency)}`,
            {
              method: 'POST',
              body: JSON.stringify({
                ...(input.id ? { id: input.id } : {}),
                tier: input.tier,
                parent_id: input.parentId ?? null,
                title,
                description: input.description ?? '',
                status: input.status ?? 'active',
                visibility: input.visibility ?? 'solo',
                due_date: input.dueDate || null,
                sort_order: input.sortOrder ?? 0,
                color: input.color || null,
                binding: serializeGoalBinding(input.binding),
                likely_failure_point: input.likelyFailurePoint ?? '',
                recovery_rule: input.recoveryRule ?? '',
                friction_level: input.frictionLevel ?? 'medium',
                scheduled_date: input.scheduledDate || null,
                estimated_sprints: input.estimatedSprints ?? 1,
                pillar_state: input.pillarState ?? 'active',
                ...(input.indicatorType ? { indicator_type: input.indicatorType } : {}),
                ...(input.demotePillarId ? { demote_pillar_id: input.demotePillarId } : {}),
                ...(input.overrideRationale ? { override_rationale: input.overrideRationale } : {}),
              }),
            },
          )
          await Promise.all([loadGoalMap(), loadFocusTelemetry(), loadAlignmentAudit()])
          return mapRawGoalNode(saved)
        },
        input.id ? 'Goal node updated' : 'Goal node added',
      )
    }

    const nowIso = new Date().toISOString()
    const nodeId = input.id || `gmn_local_${Date.now().toString(36)}`
    const nextStatus = input.status ?? 'active'
    const nextPillarState: GoalPillarState =
      input.pillarState ?? (nextStatus === 'archived' ? 'archived' : 'active')

    // Demo-mode Porter Trade-Off Gate enforcement for 4th active pillar
    if (input.tier === 'pillar' && nextPillarState === 'active' && nextStatus !== 'archived') {
      const existing = demoGoalNodes.find((n) => n.id === nodeId)
      const alreadyActive =
        existing &&
        existing.tier === 'pillar' &&
        existing.status !== 'archived' &&
        effectivePillarState(existing) === 'active'
      if (!alreadyActive) {
        const otherActive = demoGoalNodes.filter(
          (n) =>
            n.id !== nodeId &&
            n.tier === 'pillar' &&
            n.status !== 'archived' &&
            effectivePillarState(n) === 'active',
        )
        if (otherActive.length >= ACTIVE_PILLAR_CAP) {
          const cleanOverride = (input.overrideRationale ?? '').trim()
          if (input.demotePillarId) {
            const target = otherActive.find((p) => p.id === input.demotePillarId)
            if (!target) {
              throw new Error('demotePillarId must reference an active pillar')
            }
            setDemoTradeOffHistory((prev) => [
              {
                id: `trd_local_${Date.now().toString(36)}`,
                action: 'swap_to_maintenance',
                activatedPillarId: nodeId,
                activatedPillarTitle: title,
                demotedPillarId: target.id,
                demotedPillarTitle: target.title,
                rationale:
                  cleanOverride || `Moved '${target.title}' to maintenance mode to fund '${title}'.`,
                activeCountAfter: otherActive.length,
                createdAt: nowIso,
              },
              ...prev,
            ])
          } else if (cleanOverride.length >= 5) {
            setDemoTradeOffHistory((prev) => [
              {
                id: `trd_local_${Date.now().toString(36)}`,
                action: 'explicit_override',
                activatedPillarId: nodeId,
                activatedPillarTitle: title,
                demotedPillarId: null,
                demotedPillarTitle: null,
                rationale: cleanOverride,
                activeCountAfter: otherActive.length + 1,
                createdAt: nowIso,
              },
              ...prev,
            ])
          } else {
            throw new TradeOffGateError({
              code: 'TRADE_OFF_GATE_REQUIRED',
              message: PORTER_GATE_PROMPT,
              activePillarCap: ACTIVE_PILLAR_CAP,
              activePillarCount: otherActive.length,
              activePillars: otherActive.map((p) => ({
                id: p.id,
                title: p.title,
                visibility: p.visibility,
              })),
            })
          }
        }
      }
    }

    const stored: StoredGoalMapNode = {
      id: nodeId,
      ownerId: 'demo-user',
      visibility: input.visibility ?? 'solo',
      tier: input.tier,
      parentId: input.parentId ?? null,
      title,
      description: input.description ?? '',
      status: nextPillarState === 'archived' ? 'archived' : nextStatus,
      pillarState: nextPillarState,
      indicatorType:
        input.indicatorType ??
        effectiveIndicatorType({ tier: input.tier, binding: input.binding ?? null }),
      deferralCount: 0,
      lastProgressAt: nowIso,
      overrideRationale: input.overrideRationale ?? null,
      dueDate: input.dueDate || null,
      sortOrder: input.sortOrder ?? 0,
      color: input.color || null,
      binding: input.binding ?? null,
      likelyFailurePoint: input.likelyFailurePoint ?? '',
      recoveryRule: input.recoveryRule ?? '',
      frictionLevel: input.frictionLevel ?? 'medium',
      scheduledDate: input.scheduledDate || null,
      estimatedSprints: input.estimatedSprints ?? 1,
      createdAt: nowIso,
      updatedAt: nowIso,
    }
    setDemoGoalNodes((prev) => {
      const updatedPrev = input.demotePillarId
        ? prev.map((n) =>
            n.id === input.demotePillarId
              ? { ...n, pillarState: 'maintenance' as const, updatedAt: nowIso }
              : n,
          )
        : prev
      const exists = updatedPrev.some((n) => n.id === nodeId)
      return exists
        ? updatedPrev.map((n) => (n.id === nodeId ? { ...n, ...stored } : n))
        : [...updatedPrev, stored]
    })
    showToast('success', input.id ? 'Goal node updated' : 'Goal node added')
    return {
      ...stored,
      telemetry: { source: 'none', resolved: true, progressPct: null, displayValue: '', isCompleted: false },
      health: 'neutral',
      childCount: 0,
    }
  }

  const patchGoalNode = async (nodeId: string, patch: GoalNodePatchInput): Promise<void> => {
    if (mode === 'live') {
      await trackAction(
        'Updating goal node...',
        async () => {
          const body: Record<string, unknown> = {}
          if (patch.tier !== undefined) body.tier = patch.tier
          if ('parentId' in patch) body.parent_id = patch.parentId ?? null
          if (patch.title !== undefined) body.title = patch.title.trim()
          if (patch.description !== undefined) body.description = patch.description
          if (patch.status !== undefined) body.status = patch.status
          if (patch.visibility !== undefined) body.visibility = patch.visibility
          if ('dueDate' in patch) body.due_date = patch.dueDate || null
          if (patch.sortOrder !== undefined) body.sort_order = patch.sortOrder
          if ('color' in patch) body.color = patch.color || null
          if ('binding' in patch) body.binding = serializeGoalBinding(patch.binding)
          if (patch.likelyFailurePoint !== undefined) {
            body.likely_failure_point = patch.likelyFailurePoint
          }
          if (patch.recoveryRule !== undefined) body.recovery_rule = patch.recoveryRule
          if (patch.frictionLevel !== undefined) body.friction_level = patch.frictionLevel
          if ('scheduledDate' in patch) body.scheduled_date = patch.scheduledDate || null
          if (patch.estimatedSprints !== undefined) body.estimated_sprints = patch.estimatedSprints
          if (patch.pillarState !== undefined) body.pillar_state = patch.pillarState
          if (patch.indicatorType !== undefined) body.indicator_type = patch.indicatorType
          if (patch.demotePillarId) body.demote_pillar_id = patch.demotePillarId
          if (patch.overrideRationale) body.override_rationale = patch.overrideRationale

          await apiFetch(
            `/api/v1/goal-map/nodes/${encodeURIComponent(nodeId)}?currency=${encodeURIComponent(currency)}`,
            {
              method: 'PATCH',
              body: JSON.stringify(body),
            },
          )
          await Promise.all([loadGoalMap(), loadFocusTelemetry(), loadAlignmentAudit()])
        },
        'Goal node updated',
      )
      return
    }

    const existing = demoGoalNodes.find((n) => n.id === nodeId)
    if (!existing) return
    const nowIso = new Date().toISOString()
    const nextTier = patch.tier ?? existing.tier
    const nextPillarState: GoalPillarState =
      patch.pillarState ??
      (patch.status === 'archived'
        ? 'archived'
        : patch.status === 'paused' && nextTier === 'pillar'
          ? 'maintenance'
          : effectivePillarState(existing))
    const nextStatus: GoalNodeStatus =
      nextPillarState === 'archived'
        ? 'archived'
        : patch.status ?? (existing.status === 'archived' ? 'active' : existing.status)

    if (nextTier === 'pillar' && nextPillarState === 'active' && nextStatus !== 'archived') {
      const wasActive =
        existing.tier === 'pillar' &&
        existing.status !== 'archived' &&
        effectivePillarState(existing) === 'active'
      if (!wasActive) {
        const otherActive = demoGoalNodes.filter(
          (n) =>
            n.id !== nodeId &&
            n.tier === 'pillar' &&
            n.status !== 'archived' &&
            effectivePillarState(n) === 'active',
        )
        if (otherActive.length >= ACTIVE_PILLAR_CAP) {
          const cleanOverride = (patch.overrideRationale ?? '').trim()
          const nextTitle = patch.title?.trim() || existing.title
          if (patch.demotePillarId) {
            const target = otherActive.find((p) => p.id === patch.demotePillarId)
            if (!target) {
              throw new Error('demotePillarId must reference an active pillar')
            }
            setDemoTradeOffHistory((prev) => [
              {
                id: `trd_local_${Date.now().toString(36)}`,
                action: 'swap_to_maintenance',
                activatedPillarId: nodeId,
                activatedPillarTitle: nextTitle,
                demotedPillarId: target.id,
                demotedPillarTitle: target.title,
                rationale:
                  cleanOverride ||
                  `Moved '${target.title}' to maintenance mode to fund '${nextTitle}'.`,
                activeCountAfter: otherActive.length,
                createdAt: nowIso,
              },
              ...prev,
            ])
          } else if (cleanOverride.length >= 5) {
            setDemoTradeOffHistory((prev) => [
              {
                id: `trd_local_${Date.now().toString(36)}`,
                action: 'explicit_override',
                activatedPillarId: nodeId,
                activatedPillarTitle: nextTitle,
                demotedPillarId: null,
                demotedPillarTitle: null,
                rationale: cleanOverride,
                activeCountAfter: otherActive.length + 1,
                createdAt: nowIso,
              },
              ...prev,
            ])
          } else {
            throw new TradeOffGateError({
              code: 'TRADE_OFF_GATE_REQUIRED',
              message: PORTER_GATE_PROMPT,
              activePillarCap: ACTIVE_PILLAR_CAP,
              activePillarCount: otherActive.length,
              activePillars: otherActive.map((p) => ({
                id: p.id,
                title: p.title,
                visibility: p.visibility,
              })),
            })
          }
        }
      }
    }

    setDemoGoalNodes((prev) =>
      prev.map((n) => {
        if (patch.demotePillarId && n.id === patch.demotePillarId) {
          return { ...n, pillarState: 'maintenance' as const, updatedAt: nowIso }
        }
        if (n.id !== nodeId) return n
        let defCount = n.deferralCount ?? 0
        if ('dueDate' in patch && patch.dueDate && n.dueDate && patch.dueDate > n.dueDate) {
          defCount += 1
        }
        if (patch.status === 'paused' && n.status === 'active') {
          defCount += 1
        }
        return {
          ...n,
          ...(patch.tier !== undefined ? { tier: patch.tier } : {}),
          ...('parentId' in patch ? { parentId: patch.parentId ?? null } : {}),
          ...(patch.title !== undefined ? { title: patch.title.trim() } : {}),
          ...(patch.description !== undefined ? { description: patch.description } : {}),
          status: nextStatus,
          pillarState: nextPillarState,
          ...(patch.indicatorType !== undefined ? { indicatorType: patch.indicatorType } : {}),
          ...(patch.overrideRationale ? { overrideRationale: patch.overrideRationale } : {}),
          deferralCount: defCount,
          ...(patch.visibility !== undefined ? { visibility: patch.visibility } : {}),
          ...('dueDate' in patch ? { dueDate: patch.dueDate || null } : {}),
          ...(patch.sortOrder !== undefined ? { sortOrder: patch.sortOrder } : {}),
          ...('color' in patch ? { color: patch.color || null } : {}),
          ...('binding' in patch ? { binding: patch.binding ?? null } : {}),
          ...(patch.likelyFailurePoint !== undefined
            ? { likelyFailurePoint: patch.likelyFailurePoint }
            : {}),
          ...(patch.recoveryRule !== undefined ? { recoveryRule: patch.recoveryRule } : {}),
          ...(patch.frictionLevel !== undefined ? { frictionLevel: patch.frictionLevel } : {}),
          ...('scheduledDate' in patch ? { scheduledDate: patch.scheduledDate || null } : {}),
          ...(patch.estimatedSprints !== undefined
            ? { estimatedSprints: patch.estimatedSprints }
            : {}),
          updatedAt: nowIso,
        }
      }),
    )
    showToast('success', 'Goal node updated')
  }

  const resolveOrphanTodo = async (
    todoId: string,
    action: OrphanResolveAction,
    opts?: { goalNodeId?: string; deferDays?: number; deferUntil?: string },
  ): Promise<void> => {
    if (mode === 'live') {
      await trackAction(
        action === 'link'
          ? 'Linking todo to goal node...'
          : action === 'defer'
            ? 'Deferring todo...'
            : 'Archiving todo...',
        async () => {
          await apiFetch(`/api/v1/goal-map/orphans/${encodeURIComponent(todoId)}/resolve`, {
            method: 'POST',
            body: JSON.stringify({
              action,
              ...(opts?.goalNodeId ? { goal_node_id: opts.goalNodeId } : {}),
              ...(opts?.deferDays ? { defer_days: opts.deferDays } : {}),
              ...(opts?.deferUntil ? { defer_until: opts.deferUntil } : {}),
            }),
          })
          await Promise.all([loadBrain(), loadAlignmentAudit()])
        },
        action === 'link'
          ? 'Todo linked to goal graph'
          : action === 'defer'
            ? 'Todo deferred'
            : 'Todo archived',
      )
      return
    }

    const nowIso = new Date().toISOString()
    const targetNode = opts?.goalNodeId
      ? goalMap.nodes.find((n) => n.id === opts.goalNodeId)
      : undefined
    setBrainItems((prev) =>
      prev.map((item) => {
        if (item.id !== todoId) return item
        if (action === 'link' && opts?.goalNodeId) {
          return {
            ...item,
            metadata: {
              ...item.metadata,
              goal_node_id: opts.goalNodeId,
              ...(targetNode ? { goal_node_title: targetNode.title } : {}),
            },
            updatedAt: nowIso,
          }
        }
        if (action === 'defer') {
          const todayMs = Date.parse(nowIso.slice(0, 10))
          const prevMs = item.date ? Date.parse(item.date.slice(0, 10)) : todayMs
          const anchor = Number.isFinite(prevMs) ? Math.max(todayMs, prevMs) : todayMs
          const nextDue =
            opts?.deferUntil ||
            new Date(anchor + (opts?.deferDays ?? 7) * 86_400_000).toISOString().slice(0, 10)
          return {
            ...item,
            date: nextDue,
            metadata: {
              ...item.metadata,
              deferral_count: Number(item.metadata?.deferral_count ?? 0) + 1,
              last_deferred_at: nowIso,
            },
            updatedAt: nowIso,
          }
        }
        return { ...item, status: 'archived', updatedAt: nowIso }
      }),
    )
    showToast(
      'success',
      action === 'link'
        ? 'Todo linked to goal graph'
        : action === 'defer'
          ? 'Todo deferred (+7d)'
          : 'Orphan todo archived',
    )
  }

  const runOrphanSweep = async (): Promise<void> => {
    if (mode === 'live') {
      await trackAction(
        'Running orphan work sweep...',
        async () => {
          await apiFetch(`/api/v1/goal-map/orphans/sweep?scope=${encodeURIComponent(scope)}`, {
            method: 'POST',
          })
          await loadAlignmentAudit()
        },
        'Orphan work sweep completed',
      )
      return
    }

    setDemoLatestSweep({
      sweptAt: new Date().toISOString(),
      openTodosCount: alignmentAudit.orphanWork.openTodosCount,
      linkedTodosCount: alignmentAudit.orphanWork.linkedTodosCount,
      orphanCount: alignmentAudit.orphanWork.orphanCount,
      orphanRatioPct: alignmentAudit.orphanWork.orphanRatioPct,
      orphanIds: alignmentAudit.orphanWork.orphanTodos.map((t) => t.id),
    })
    showToast('success', 'Orphan work sweep completed')
  }

  const generateExecutiveReview = async (opts?: {
    quarter?: string
    stagnantDays?: number
    saveToBrain?: boolean
  }): Promise<ExecutiveReviewMemo | null> => {
    if (mode === 'live') {
      return trackAction(
        opts?.saveToBrain ? 'Generating & saving executive review...' : 'Synthesizing executive review...',
        async () => {
          const res = await apiFetch<Record<string, unknown>>('/api/v1/goal-map/reviews/generate', {
            method: 'POST',
            body: JSON.stringify({
              ...(opts?.quarter ? { quarter: opts.quarter } : {}),
              scope,
              currency,
              stagnant_days: opts?.stagnantDays ?? 30,
              save_to_brain: Boolean(opts?.saveToBrain),
            }),
          })
          const mapped = mapRawExecutiveReview(res)
          setLiveExecutiveReviews((prev) => [mapped, ...prev.filter((r) => r.id !== mapped.id)])
          if (opts?.saveToBrain) {
            await loadBrain()
          }
          return mapped
        },
        opts?.saveToBrain
          ? 'Executive review saved to Second Brain'
          : 'Quarterly executive review generated',
      )
    }

    const now = new Date()
    const nowIso = now.toISOString()
    const todayIso = nowIso.slice(0, 10)
    const quarter =
      opts?.quarter || `${now.getUTCFullYear()}-Q${Math.floor(now.getUTCMonth() / 3) + 1}`
    const audit = alignmentAudit
    const unwiredIds = new Set(audit.indicatorAudit.unwiredLaggingMilestones.map((m) => m.id))

    const flaggedMilestones = goalMap.nodes
      .filter((n) => n.tier === 'milestone' && n.status !== 'completed')
      .map((n) => {
        const reasons: string[] = []
        const defCnt = n.deferralCount ?? 0
        if (defCnt >= 2) reasons.push(`deferred ${defCnt} times`)
        if (n.status === 'paused') reasons.push('currently paused')
        if (n.dueDate && n.dueDate < todayIso) reasons.push(`past target date (${n.dueDate})`)
        if (unwiredIds.has(n.id)) reasons.push('unwired lagging outcome (no leading leaf)')
        if (reasons.length === 0) return null
        const parent = n.parentId ? goalMap.nodes.find((p) => p.id === n.parentId) : undefined
        return {
          id: n.id,
          title: n.title,
          pillarTitle: parent?.tier === 'pillar' ? parent.title : null,
          status: n.status,
          health: n.health,
          progressPct: n.telemetry.progressPct,
          dueDate: n.dueDate ?? null,
          deferralCount: defCnt,
          reasons,
        }
      })
      .filter((x): x is NonNullable<typeof x> => x !== null)

    const flaggedTodos = scopedBrainItems
      .filter((t) => t.type === 'todo' && t.status === 'open')
      .map((t) => {
        const defCnt = Number(t.metadata?.deferral_count ?? 0)
        const reasons: string[] = []
        if (defCnt >= 2) reasons.push(`deferred ${defCnt} times`)
        if (t.date && t.date.slice(0, 10) < todayIso) reasons.push(`overdue since ${t.date.slice(0, 10)}`)
        if (reasons.length === 0) return null
        return {
          id: t.id,
          title: t.title,
          date: t.date ?? null,
          deferralCount: defCnt,
          reasons,
        }
      })
      .filter((x): x is NonNullable<typeof x> => x !== null)

    const questions: string[] = []
    if (flaggedMilestones.length > 0) {
      questions.push(
        `Is ${flaggedMilestones
          .slice(0, 3)
          .map((m) => `'${m.title}'`)
          .join(', ')} still the right target? Repeated deferrals or unwired goals often signal shifted priorities.`,
      )
    }
    if (audit.branchAllocation.overCap || audit.branchAllocation.overallocatedPillars.length > 0) {
      questions.push(
        `Capacity is fixed (${audit.branchAllocation.activeCount}/${audit.branchAllocation.activePillarCap} active pillars). Which branch should move to maintenance mode next quarter?`,
      )
    }
    if (audit.indicatorAudit.unwiredLaggingCount > 0) {
      questions.push(
        `Lagging outcomes (${audit.indicatorAudit.unwiredLaggingMilestones
          .slice(0, 3)
          .map((m) => `'${m.title}'`)
          .join(', ')}) lack controllable leading Leaf Nodes. What weekly input will you commit to—or should the target be pruned?`,
      )
    }
    if (audit.orphanWork.orphanCount > 0) {
      questions.push(
        `${audit.orphanWork.orphanCount} open todos (${audit.orphanWork.orphanRatioPct}% of open work) are unlinked to any Goal Mind Map branch. Which represent busywork to archive?`,
      )
    }
    if (questions.length === 0) {
      questions.push(
        `Your system is aligned (${audit.alignmentScore}/100). Are your current active pillars ambitious enough for your 3-year North Star?`,
      )
    }

    const markdownMemo = [
      `# ${quarter} Quarterly Double-Loop Executive Review`,
      '',
      `**Scope:** ${scope} | **Alignment Score:** ${audit.alignmentScore}/100 | **Overall Progress:** ${goalMap.summary.overallProgressPct}%`,
      '',
      '## Focus Load & Allocation',
      `- Primary Branches: ${audit.branchAllocation.activeCount}/${audit.branchAllocation.activePillarCap} active, ${audit.branchAllocation.maintenanceCount} maintenance`,
      `- Unwired Lagging Milestones: ${audit.indicatorAudit.unwiredLaggingCount}`,
      `- Orphan Open Todos: ${audit.orphanWork.orphanCount}/${audit.orphanWork.openTodosCount} (${audit.orphanWork.orphanRatioPct}%)`,
      '',
      '## Double-Loop Reflection Questions',
      ...questions.map((q, i) => `${i + 1}. ${q}`),
    ].join('\n')

    const reviewId = `rev_local_${Date.now().toString(36)}`
    let brainItemId: string | null = null
    if (opts?.saveToBrain) {
      const saved = await upsertBrainItem({
        type: 'note',
        title: `${quarter} Quarterly Double-Loop Executive Review`,
        content: markdownMemo,
        date: todayIso,
        tags: ['executive-review', 'hbr-strategy', quarter.toLowerCase()],
        searchKeywords: ['executive', 'review', 'quarterly', 'double-loop', 'strategy'],
        visibility: scope,
        metadata: { knowledge_layer: 'distilled', review_id: reviewId, quarter },
      })
      brainItemId = saved?.id ?? null
    }

    const review: ExecutiveReviewMemo = {
      id: reviewId,
      quarter,
      scope,
      currency,
      alignmentScore: audit.alignmentScore,
      metrics: {
        overallProgressPct: goalMap.summary.overallProgressPct,
        alignmentScore: audit.alignmentScore,
        activePillarCount: audit.branchAllocation.activeCount,
        activePillarCap: audit.branchAllocation.activePillarCap,
        maintenancePillarCount: audit.branchAllocation.maintenanceCount,
        overallocatedPillarCount: audit.branchAllocation.overallocatedPillars.length,
        porterOverridesCount: audit.tradeOffHistory.filter((t) => t.action === 'explicit_override')
          .length,
        unwiredLaggingCount: audit.indicatorAudit.unwiredLaggingCount,
        orphanTodoCount: audit.orphanWork.orphanCount,
        orphanRatioPct: audit.orphanWork.orphanRatioPct,
        flaggedMilestonesCount: flaggedMilestones.length,
        flaggedTodosCount: flaggedTodos.length,
        focusSprints90d: focusTelemetry.summary.completedSprints,
        focusHours90d: Math.round((focusTelemetry.summary.totalFocusMinutes / 60) * 10) / 10,
        workouts30d: scopedBrainWorkoutStats.workouts_30d,
      },
      flaggedMilestones,
      flaggedTodos,
      overallocatedPillars: audit.branchAllocation.overallocatedPillars,
      capacityWarnings: audit.branchAllocation.capacityWarnings,
      doubleLoopQuestions: questions,
      markdownMemo,
      brainItemId,
      createdAt: nowIso,
    }
    setDemoExecutiveReviews((prev) => [review, ...prev])
    showToast(
      'success',
      opts?.saveToBrain
        ? 'Executive review saved to Second Brain'
        : 'Quarterly executive review generated',
    )
    return review
  }

  const updateMilestonePremortem = async (
    nodeId: string,
    likelyFailurePoint: string,
    recoveryRule: string,
  ): Promise<void> => {
    if (mode === 'live') {
      await trackAction(
        'Saving pre-mortem protocol...',
        async () => {
          await apiFetch(
            `/api/v1/goal-map/nodes/${encodeURIComponent(nodeId)}/premortem?currency=${encodeURIComponent(currency)}`,
            {
              method: 'PATCH',
              body: JSON.stringify({
                likely_failure_point: likelyFailurePoint.trim(),
                recovery_rule: recoveryRule.trim(),
              }),
            },
          )
          await loadGoalMap()
        },
        'Pre-mortem protocol saved',
      )
      return
    }
    setDemoGoalNodes((prev) =>
      prev.map((n) =>
        n.id === nodeId
          ? {
              ...n,
              likelyFailurePoint: likelyFailurePoint.trim(),
              recoveryRule: recoveryRule.trim(),
              updatedAt: new Date().toISOString(),
            }
          : n,
      ),
    )
    showToast('success', 'Pre-mortem protocol saved')
  }

  const logFocusSprint = async (input: FocusSprintInput): Promise<FocusSprintResult | null> => {
    if (mode === 'live') {
      return trackAction(
        'Logging focus sprint...',
        async () => {
          const res = await apiFetch<{
            sprint: RawFocusSprint
            reinforcement: {
              triggered: boolean
              cue_type?: FocusReinforcement['cueType']
              message?: string | null
            }
            daily_load: RawDailyUltradianLoad
          }>('/api/v1/focus/sprints', {
            method: 'POST',
            body: JSON.stringify({
              node_id: input.nodeId,
              duration_minutes: Math.max(1, Math.min(240, Math.round(input.durationMinutes))),
              planned_minutes: input.plannedMinutes ?? 90,
              ...(input.date ? { date: input.date } : {}),
              ...(input.startedAt ? { started_at: input.startedAt } : {}),
              ...(input.completedAt ? { completed_at: input.completedAt } : {}),
              status: input.status ?? 'completed',
              effort_rpe: input.effortRpe ?? null,
              friction_note: input.frictionNote ?? '',
              mark_leaf_done: Boolean(input.markLeafDone),
            }),
          })
          await Promise.all([loadGoalMap(), loadFocusTelemetry()])
          return {
            sprint: mapRawFocusSprint(res.sprint),
            reinforcement: {
              triggered: Boolean(res.reinforcement?.triggered),
              cueType: res.reinforcement?.cue_type ?? null,
              message: res.reinforcement?.message ?? null,
            },
            dailyLoad: mapRawDailyLoad(res.daily_load),
          }
        },
        'Focus sprint logged',
      )
    }

    const node = demoGoalNodes.find((n) => n.id === input.nodeId)
    if (!node) return null
    const nowIso = new Date().toISOString()
    const sprintDate = input.date || nowIso.slice(0, 10)
    const sprintId = `fsp_local_${Date.now().toString(36)}_${demoFocusSprints.length + 1}`
    const status: FocusSprintStatus = input.status ?? 'completed'
    const nextNodes =
      input.markLeafDone && status === 'completed'
        ? demoGoalNodes.map((n) =>
            n.id === input.nodeId ? { ...n, status: 'completed' as const, updatedAt: nowIso } : n,
          )
        : demoGoalNodes

    let milestoneCompleted = false
    if (input.markLeafDone && status === 'completed' && node.parentId) {
      const parent = nextNodes.find((n) => n.id === node.parentId)
      if (parent?.tier === 'milestone') {
        const siblings = nextNodes.filter(
          (n) => n.parentId === parent.id && n.tier === 'leaf' && n.status !== 'archived',
        )
        milestoneCompleted = siblings.length > 0 && siblings.every((s) => s.status === 'completed')
      }
    }

    const reinforcement = evaluateDemoReinforcement({
      sprintId,
      status,
      effortRpe: input.effortRpe ?? null,
      frictionNote: input.frictionNote ?? '',
      milestoneCompleted,
    })

    const createdSprint: FocusSprint = {
      id: sprintId,
      ownerId: 'demo-user',
      visibility: node.visibility,
      nodeId: node.id,
      nodeTitle: node.title,
      parentMilestoneId: node.parentId,
      date: sprintDate,
      startedAt: input.startedAt ?? nowIso,
      completedAt: input.completedAt ?? nowIso,
      plannedMinutes: input.plannedMinutes ?? 90,
      durationMinutes: Math.max(1, Math.min(240, Math.round(input.durationMinutes))),
      status,
      frictionLevel: node.frictionLevel ?? 'medium',
      effortRpe: input.effortRpe ?? null,
      frictionNote: (input.frictionNote ?? '').trim(),
      reinforcementTriggered: reinforcement.triggered,
      reinforcementCueType: reinforcement.cueType,
      reinforcementMessage: reinforcement.message,
      createdAt: nowIso,
    }

    const nextSprints = [createdSprint, ...demoFocusSprints]
    if (input.markLeafDone && status === 'completed') {
      setDemoGoalNodes(nextNodes)
    }
    setDemoFocusSprints(nextSprints)
    const nextTel = computeDemoFocusTelemetry({
      sprints: nextSprints,
      nodes: nextNodes,
      brainItems: scopedBrainItems,
      scope,
    })
    showToast('success', 'Focus sprint logged')
    return {
      sprint: createdSprint,
      reinforcement,
      dailyLoad: nextTel.targetDayLoad,
    }
  }

  const deleteGoalNode = async (nodeId: string, cascade = false): Promise<void> => {
    if (mode === 'live') {
      await trackAction(
        'Deleting goal node...',
        async () => {
          await apiFetch(
            `/api/v1/goal-map/nodes/${encodeURIComponent(nodeId)}?cascade=${cascade ? 'true' : 'false'}`,
            { method: 'DELETE' },
          )
          await loadGoalMap()
        },
        'Goal node deleted',
      )
      return
    }

    setDemoGoalNodes((prev) => {
      const toRemove = new Set<string>([nodeId])
      if (cascade) {
        let added = true
        while (added) {
          added = false
          for (const n of prev) {
            if (n.parentId && toRemove.has(n.parentId) && !toRemove.has(n.id)) {
              toRemove.add(n.id)
              added = true
            }
          }
        }
      }
      return prev.filter((n) => !toRemove.has(n.id))
    })
    showToast('info', 'Goal node deleted')
  }

  return (
    <ArcaContext.Provider
      value={{
        mode,
        authenticated,
        userId,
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
        refreshData,
        activeTab,
        setActiveTab,
        brainSubTab,
        setBrainSubTab,
        openGoalMindMap,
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
        brainItems: scopedBrainItems,
        brainWorkoutStats: scopedBrainWorkoutStats,
        brainLoading,
        loadBrain,
        upsertBrainItem,
        patchBrainItem,
        deleteBrainItem,
        documents,
        documentsLoading,
        selectedDocumentId,
        openDocumentInspector,
        closeDocumentInspector,
        loadDocuments,
        searchDocuments,
        uploadDocument,
        updateDocument,
        deleteDocument,
        reextractDocument,
        goalMap,
        goalMapLoading,
        goalMapLens,
        setGoalMapLens,
        loadGoalMap,
        upsertGoalNode,
        patchGoalNode,
        deleteGoalNode,
        focusSprints,
        focusTelemetry,
        focusLoading,
        loadFocusTelemetry,
        logFocusSprint,
        updateMilestonePremortem,
        alignmentAudit,
        alignmentLoading,
        executiveReviews,
        loadAlignmentAudit,
        resolveOrphanTodo,
        runOrphanSweep,
        generateExecutiveReview,
        loadExecutiveReviews,
        accounts: scopedAccounts,
        allAccounts: nonBrokerageAccounts,
        syncedEquityPortfolios,
        equitiesTotalInCurrency,
        commodityPrices,
        netWorthHistory,
        budget,
        latestDigest,
        accountTxns,
        expenses: scope === 'household' ? expenses : expenses.filter((e) => e.owner === 'me'),
        availableCategories,
        rules,
        portfolios,
        holdings,
        goals,
        automations,
        netWorthInCurrency,
        assetsInCurrency,
        liabilitiesInCurrency,
        addExpense,
        updateExpense,
        deleteExpense,
        categorizeExpense,
        createCategoryRule,
        deleteCategoryRule,
        saveBudget,
        uploadExpensesCsv,
        previewExpensesCsv,
        commitExpensesCsv,
        backfillNetWorthHistory,
        uploadAccountStatementCsv,
        uploadBrokerCsv,
        createAccount,
        updateAccountBalance,
        updateAccount,
        deleteAccount,
        loadAccountTransactions,
        addAccountTransaction,
        createPortfolio,
        deletePortfolio,
        upsertHolding,
        deleteHolding,
        recordManualTrade,
        createGoal,
        updateGoal,
        deleteGoal,
        addTransfer,
        addGoalContribution,
        toggleAutomation,
        runAutomationNow,
        createInviteCode,
        joinHousehold,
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
