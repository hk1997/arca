import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type PointerEvent as ReactPointerEvent,
  type WheelEvent as ReactWheelEvent,
} from 'react'
import {
  Activity,
  AlertTriangle,
  BookOpen,
  Brain,
  Check,
  CheckCircle2,
  Circle,
  Compass,
  Eye,
  Focus,
  Link2,
  Maximize2,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  Target,
  Trash2,
  Unlink,
  Users,
  User,
  X,
  ZoomIn,
  ZoomOut,
} from 'lucide-react'
import {
  type BrainVisibility,
  type CurrencyCode,
  type GoalBindingKind,
  type GoalBindingMetric,
  type GoalFrictionLevel,
  type GoalHealthStatus,
  type GoalIndicatorType,
  type GoalMapLens,
  type GoalMapNode,
  type GoalNodeBinding,
  type GoalNodeStatus,
  type GoalNodeTier,
  type GoalPillarState,
  type TradeOffGatePayload,
} from '../data/mockData'
import { computeFitTransform, computeGoalMapLayout, TIER_RADII } from '../lib/goalMapLayout'
import {
  type GoalNodePatchInput,
  type GoalNodeUpsertInput,
  TradeOffGateError,
  useArca,
} from '../state/arcaStore'
import { ExecutiveReviewModal } from './ExecutiveReviewModal'
import { FocusExecutionPanel } from './FocusExecutionPanel'
import { OrphanWorkDrawer } from './OrphanWorkDrawer'
import { TradeOffGateModal } from './TradeOffGateModal'

interface LensDefinition {
  id: GoalMapLens
  label: string
  description: string
  available: boolean
  phaseBadge?: string
}

const GOAL_MAP_LENSES: LensDefinition[] = [
  {
    id: 'telemetry',
    label: 'Telemetry',
    description: 'Live progress rings, pillar health & completed behavior fading',
    available: true,
  },
  {
    id: 'focus',
    label: 'Focus',
    description: 'Foveal Focus Mode, 90m ultradian sprint timer & biological load guardrails',
    available: true,
  },
  {
    id: 'alignment',
    label: 'Alignment',
    description: 'HBR strategy: Porter 3-pillar cap, unwired lagging goals & orphan work',
    available: true,
  },
]

const HEALTH_STYLE: Record<
  GoalHealthStatus,
  { stroke: string; text: string; bg: string; border: string; label: string }
> = {
  green: {
    stroke: '#22c58b',
    text: 'text-[#22c58b]',
    bg: 'bg-[#22c58b]/15',
    border: 'border-[#22c58b]/50',
    label: 'Green',
  },
  amber: {
    stroke: '#e5a54b',
    text: 'text-[#e5a54b]',
    bg: 'bg-[#e5a54b]/15',
    border: 'border-[#e5a54b]/50',
    label: 'Amber',
  },
  red: {
    stroke: '#f06464',
    text: 'text-[#f06464]',
    bg: 'bg-[#f06464]/15',
    border: 'border-[#f06464]/50',
    label: 'Red',
  },
  neutral: {
    stroke: '#687588',
    text: 'text-[#98a4b5]',
    bg: 'bg-[#171d26]',
    border: 'border-[#2d3848]',
    label: 'Neutral',
  },
}

const TIER_LABEL: Record<GoalNodeTier, string> = {
  core: 'North Star',
  pillar: 'Pillar',
  milestone: 'Milestone',
  leaf: 'Action',
}

const NEXT_TIER: Record<GoalNodeTier, GoalNodeTier | null> = {
  core: 'pillar',
  pillar: 'milestone',
  milestone: 'leaf',
  leaf: null,
}

const ALLOWED_PARENT_TIERS: Record<GoalNodeTier, Array<GoalNodeTier | null>> = {
  core: [null],
  pillar: [null, 'core'],
  milestone: ['pillar', 'core'],
  leaf: ['milestone', 'pillar'],
}

const BINDING_KIND_LABELS: Record<GoalBindingKind, string> = {
  financial_goal: 'Financial Goal',
  account: 'Account Balance',
  portfolio: 'Investment Portfolio',
  net_worth: 'Total Net Worth',
  workout_pr: 'Workout Exercise PR',
  workout_metric: 'Workout Consistency Metric',
  brain_todo: 'Second Brain Todo',
  brain_memory: 'Pinned Vision Memory',
}

function ProgressRing({
  pct,
  stroke,
  size = 36,
  strokeWidth = 3.5,
}: {
  pct: number | null
  stroke: string
  size?: number
  strokeWidth?: number
}) {
  const r = (size - strokeWidth) / 2
  const circumference = 2 * Math.PI * r
  const clamped = pct === null ? 0 : Math.max(0, Math.min(100, pct))
  const offset = circumference - (clamped / 100) * circumference

  return (
    <svg width={size} height={size} className="shrink-0 -rotate-90" aria-hidden="true">
      <circle
        cx={size / 2}
        cy={size / 2}
        r={r}
        fill="none"
        stroke="#1f2733"
        strokeWidth={strokeWidth}
      />
      {pct !== null && (
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={stroke}
          strokeWidth={strokeWidth}
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={offset}
        />
      )}
    </svg>
  )
}

export function GoalMindMapPanel() {
  const {
    currency,
    goalMap,
    goalMapLoading,
    goalMapLens,
    setGoalMapLens,
    loadGoalMap,
    upsertGoalNode,
    patchGoalNode,
    deleteGoalNode,
    focusTelemetry,
    loadFocusTelemetry,
    updateMilestonePremortem,
    alignmentAudit,
    alignmentLoading,
    executiveReviews,
    loadAlignmentAudit,
    resolveOrphanTodo,
    runOrphanSweep,
    generateExecutiveReview,
    goals,
    allAccounts,
    portfolios,
    brainItems,
    brainWorkoutStats,
  } = useArca()

  const canvasRef = useRef<HTMLDivElement | null>(null)
  const dragRef = useRef<{ active: boolean; startX: number; startY: number; origTx: number; origTy: number }>({
    active: false,
    startX: 0,
    startY: 0,
    origTx: 0,
    origTy: 0,
  })
  const [dragging, setDragging] = useState(false)
  const [transform, setTransform] = useState<{ scale: number; tx: number; ty: number }>({
    scale: 0.62,
    tx: 380,
    ty: 280,
  })

  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [drawerMode, setDrawerMode] = useState<'inspect' | 'create' | 'edit'>('inspect')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [cascadeDelete, setCascadeDelete] = useState(false)
  const [saving, setSaving] = useState(false)
  const [fovealLeafId, setFovealLeafId] = useState<string | null>(null)
  const [editingPremortem, setEditingPremortem] = useState(false)
  const [inlineFailurePoint, setInlineFailurePoint] = useState('')
  const [inlineRecoveryRule, setInlineRecoveryRule] = useState('')

  // Phase 3 HBR Strategy UI state
  const [orphanDrawerOpen, setOrphanDrawerOpen] = useState(false)
  const [reviewModalOpen, setReviewModalOpen] = useState(false)
  const [tradeOffPending, setTradeOffPending] = useState<{
    gate: TradeOffGatePayload
    pendingTitle: string
    retry: (opts: { demotePillarId?: string; overrideRationale?: string }) => Promise<void>
  } | null>(null)
  const [tradeOffSubmitting, setTradeOffSubmitting] = useState(false)

  // Node form state
  const [formTier, setFormTier] = useState<GoalNodeTier>('pillar')
  const [formParentId, setFormParentId] = useState<string>('')
  const [formTitle, setFormTitle] = useState('')
  const [formDescription, setFormDescription] = useState('')
  const [formStatus, setFormStatus] = useState<GoalNodeStatus>('active')
  const [formPillarState, setFormPillarState] = useState<GoalPillarState>('active')
  const [formIndicatorType, setFormIndicatorType] = useState<GoalIndicatorType>('lagging')
  const [formDueDate, setFormDueDate] = useState('')
  const [formVisibility, setFormVisibility] = useState<BrainVisibility>('solo')
  const [formBindingKind, setFormBindingKind] = useState<GoalBindingKind | ''>('')
  const [formEntityId, setFormEntityId] = useState('')
  const [formExerciseName, setFormExerciseName] = useState('')
  const [formMetric, setFormMetric] = useState<GoalBindingMetric>('workouts_7d')
  const [formTargetValue, setFormTargetValue] = useState('')
  const [formBindingCurrency, setFormBindingCurrency] = useState<CurrencyCode>(currency)
  const [formTodoTag, setFormTodoTag] = useState('')
  const [formFailurePoint, setFormFailurePoint] = useState('')
  const [formRecoveryRule, setFormRecoveryRule] = useState('')
  const [formFrictionLevel, setFormFrictionLevel] = useState<GoalFrictionLevel>('medium')
  const [formScheduledDate, setFormScheduledDate] = useState('')
  const [formEstimatedSprints, setFormEstimatedSprints] = useState('1')

  const layout = useMemo(() => computeGoalMapLayout(goalMap.nodes), [goalMap.nodes])

  const nodesById = useMemo(
    () => new Map(goalMap.nodes.map((n) => [n.id, n])),
    [goalMap.nodes],
  )

  const selectedNode = useMemo(
    () => (selectedId ? nodesById.get(selectedId) ?? null : null),
    [nodesById, selectedId],
  )

  const isAlignmentLensActive = goalMapLens === 'alignment'

  const unwiredLaggingIds = useMemo(
    () => new Set(alignmentAudit.indicatorAudit.unwiredLaggingMilestones.map((m) => m.id)),
    [alignmentAudit.indicatorAudit.unwiredLaggingMilestones],
  )

  const overallocatedPillarIds = useMemo(
    () => new Set(alignmentAudit.branchAllocation.overallocatedPillars.map((p) => p.id)),
    [alignmentAudit.branchAllocation.overallocatedPillars],
  )

  const activeFocusLeaf = useMemo(() => {
    if (fovealLeafId) {
      const n = nodesById.get(fovealLeafId)
      if (n && n.tier === 'leaf') return n
    }
    if (goalMapLens === 'focus') {
      if (selectedNode?.tier === 'leaf') return selectedNode
      return (
        goalMap.nodes.find((n) => n.tier === 'leaf' && n.status !== 'completed') ??
        goalMap.nodes.find((n) => n.tier === 'leaf') ??
        null
      )
    }
    return null
  }, [fovealLeafId, goalMapLens, nodesById, selectedNode, goalMap.nodes])

  const isFovealFocusActive = Boolean(activeFocusLeaf)

  const activeFocusPathIds = useMemo(() => {
    const ids = new Set<string>()
    let cursor: GoalMapNode | undefined = activeFocusLeaf ?? undefined
    while (cursor) {
      ids.add(cursor.id)
      cursor = cursor.parentId ? nodesById.get(cursor.parentId) : undefined
    }
    return ids
  }, [activeFocusLeaf, nodesById])

  const activeFocusParentMilestone = useMemo(() => {
    if (!activeFocusLeaf?.parentId) return null
    const parent = nodesById.get(activeFocusLeaf.parentId)
    return parent && parent.tier === 'milestone' ? parent : null
  }, [activeFocusLeaf, nodesById])

  const handleToggleFocusLens = (enable?: boolean) => {
    const next = enable !== undefined ? enable : !isFovealFocusActive
    if (next) {
      const targetLeaf =
        selectedNode?.tier === 'leaf'
          ? selectedNode
          : (goalMap.nodes.find((n) => n.tier === 'leaf' && n.status !== 'completed') ??
            goalMap.nodes.find((n) => n.tier === 'leaf') ??
            null)
      setGoalMapLens('focus')
      if (targetLeaf) {
        setSelectedId(targetLeaf.id)
        setFovealLeafId(targetLeaf.id)
        setDrawerMode('inspect')
      }
    } else {
      setFovealLeafId(null)
      if (goalMapLens === 'focus') setGoalMapLens('telemetry')
    }
  }

  // Auto-select core (or first node) if nothing is selected yet
  useEffect(() => {
    if (drawerMode !== 'inspect') return
    if (selectedId && goalMap.nodes.some((n) => n.id === selectedId)) return
    const core = goalMap.nodes.find((n) => n.tier === 'core') ?? goalMap.nodes[0] ?? null
    setSelectedId(core ? core.id : null)
  }, [goalMap.nodes, selectedId, drawerMode])

  const fitView = useCallback(() => {
    const rect = canvasRef.current?.getBoundingClientRect()
    const w = rect && rect.width > 0 ? rect.width : 760
    const h = rect && rect.height > 0 ? rect.height : 560
    setTransform(computeFitTransform(layout.bounds, w, h, 36))
  }, [layout.bounds])

  // Fit on initial mount and whenever node count changes significantly
  const prevNodeCountRef = useRef<number>(-1)
  useEffect(() => {
    if (prevNodeCountRef.current !== goalMap.nodes.length) {
      prevNodeCountRef.current = goalMap.nodes.length
      fitView()
    }
  }, [goalMap.nodes.length, fitView])

  const zoomBy = (factor: number) => {
    const rect = canvasRef.current?.getBoundingClientRect()
    const cx = rect && rect.width > 0 ? rect.width / 2 : 380
    const cy = rect && rect.height > 0 ? rect.height / 2 : 280
    setTransform((prev) => {
      const nextScale = Math.max(0.3, Math.min(1.8, Number((prev.scale * factor).toFixed(3))))
      const ratio = nextScale / prev.scale
      return {
        scale: nextScale,
        tx: cx - (cx - prev.tx) * ratio,
        ty: cy - (cy - prev.ty) * ratio,
      }
    })
  }

  const resetView = () => {
    const rect = canvasRef.current?.getBoundingClientRect()
    const w = rect && rect.width > 0 ? rect.width : 760
    const h = rect && rect.height > 0 ? rect.height : 560
    setTransform({ scale: 0.72, tx: w / 2, ty: h / 2 })
  }

  const handlePointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if ((e.target as HTMLElement).closest('button')) return
    dragRef.current = {
      active: true,
      startX: e.clientX,
      startY: e.clientY,
      origTx: transform.tx,
      origTy: transform.ty,
    }
    setDragging(true)
    e.currentTarget.setPointerCapture?.(e.pointerId)
  }

  const handlePointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (!dragRef.current.active) return
    const dx = e.clientX - dragRef.current.startX
    const dy = e.clientY - dragRef.current.startY
    setTransform((prev) => ({
      ...prev,
      tx: dragRef.current.origTx + dx,
      ty: dragRef.current.origTy + dy,
    }))
  }

  const handlePointerUp = () => {
    dragRef.current.active = false
    setDragging(false)
  }

  const handleWheel = (e: ReactWheelEvent<HTMLDivElement>) => {
    if (e.deltaY === 0) return
    const factor = e.deltaY < 0 ? 1.1 : 0.9
    zoomBy(factor)
  }

  const brainTodos = useMemo(
    () => brainItems.filter((i) => i.type === 'todo' && i.status !== 'archived'),
    [brainItems],
  )

  const brainMemories = useMemo(
    () =>
      [...brainItems]
        .filter((i) => (i.type === 'memory' || i.type === 'note') && i.status !== 'archived')
        .sort((a, b) => Number(b.pinned) - Number(a.pinned)),
    [brainItems],
  )

  const validParentsForForm = useMemo(() => {
    const allowed = ALLOWED_PARENT_TIERS[formTier]
    return goalMap.nodes.filter(
      (n) =>
        (drawerMode !== 'edit' || n.id !== selectedId) &&
        allowed.includes(n.tier),
    )
  }, [formTier, goalMap.nodes, drawerMode, selectedId])

  const openCreateForm = (tier: GoalNodeTier, parentId: string | null) => {
    setFormTier(tier)
    setFormParentId(parentId ?? '')
    setFormTitle('')
    setFormDescription('')
    setFormStatus('active')
    setFormPillarState('active')
    setFormIndicatorType(tier === 'leaf' ? 'leading' : tier === 'milestone' ? 'lagging' : 'unclassified')
    setFormDueDate('')
    setFormVisibility('solo')
    setFormBindingKind('')
    setFormEntityId('')
    setFormExerciseName(brainWorkoutStats.exercise_prs[0]?.exercise ?? '')
    setFormMetric('workouts_7d')
    setFormTargetValue('')
    setFormBindingCurrency(currency)
    setFormTodoTag('')
    setFormFailurePoint('')
    setFormRecoveryRule('')
    setFormFrictionLevel('medium')
    setFormScheduledDate('')
    setFormEstimatedSprints('1')
    setConfirmDelete(false)
    setEditingPremortem(false)
    setDrawerMode('create')
  }

  const openEditForm = (node: GoalMapNode) => {
    setFormTier(node.tier)
    setFormParentId(node.parentId ?? '')
    setFormTitle(node.title)
    setFormDescription(node.description)
    setFormStatus(node.status)
    setFormPillarState(node.pillarState ?? 'active')
    setFormIndicatorType(
      node.indicatorType ??
        (node.tier === 'leaf' ? 'leading' : node.tier === 'milestone' ? 'lagging' : 'unclassified'),
    )
    setFormDueDate(node.dueDate ?? '')
    setFormVisibility(node.visibility)
    const b = node.binding
    setFormBindingKind(b?.kind ?? '')
    setFormEntityId(b?.entityId ?? '')
    setFormExerciseName(b?.exerciseName ?? '')
    setFormMetric(
      b?.metric ?? (b?.kind === 'workout_pr' ? 'max_weight_kg' : 'workouts_7d'),
    )
    setFormTargetValue(b?.targetValue != null ? String(b.targetValue) : '')
    setFormBindingCurrency(b?.currency ?? currency)
    setFormTodoTag(b?.todoTag ?? '')
    setFormFailurePoint(node.likelyFailurePoint ?? '')
    setFormRecoveryRule(node.recoveryRule ?? '')
    setFormFrictionLevel(node.frictionLevel ?? 'medium')
    setFormScheduledDate(node.scheduledDate ?? '')
    setFormEstimatedSprints(String(node.estimatedSprints ?? 1))
    setConfirmDelete(false)
    setEditingPremortem(false)
    setDrawerMode('edit')
  }

  const buildBindingFromForm = (): GoalNodeBinding | null => {
    if (!formBindingKind) return null
    const parsedTarget = formTargetValue.trim() ? Number(formTargetValue) : null
    const validTarget =
      parsedTarget !== null && Number.isFinite(parsedTarget) && parsedTarget > 0
        ? parsedTarget
        : null

    if (formBindingKind === 'financial_goal') {
      return { kind: 'financial_goal', entityId: formEntityId || null }
    }
    if (formBindingKind === 'account') {
      return {
        kind: 'account',
        entityId: formEntityId || null,
        metric: 'balance',
        targetValue: validTarget,
        currency: formBindingCurrency,
      }
    }
    if (formBindingKind === 'portfolio') {
      return {
        kind: 'portfolio',
        entityId: formEntityId || null,
        metric: 'value',
        targetValue: validTarget,
        currency: formBindingCurrency,
      }
    }
    if (formBindingKind === 'net_worth') {
      return {
        kind: 'net_worth',
        metric: 'value',
        targetValue: validTarget,
        currency: formBindingCurrency,
      }
    }
    if (formBindingKind === 'workout_pr') {
      const m: GoalBindingMetric =
        formMetric === 'max_distance_km' ? 'max_distance_km' : 'max_weight_kg'
      return {
        kind: 'workout_pr',
        exerciseName: formExerciseName.trim() || null,
        metric: m,
        targetValue: validTarget,
      }
    }
    if (formBindingKind === 'workout_metric') {
      return {
        kind: 'workout_metric',
        metric: formMetric,
        targetValue: validTarget,
      }
    }
    if (formBindingKind === 'brain_todo') {
      return {
        kind: 'brain_todo',
        entityId: formEntityId || null,
        todoTag: formEntityId ? null : formTodoTag.trim().replace(/^#/, '') || null,
      }
    }
    return {
      kind: 'brain_memory',
      entityId: formEntityId || null,
    }
  }

  const runPatchWithTradeOffGate = async (
    nodeId: string,
    nodeTitle: string,
    patch: GoalNodePatchInput,
  ) => {
    try {
      await patchGoalNode(nodeId, patch)
      return true
    } catch (err: unknown) {
      if (err instanceof TradeOffGateError) {
        setTradeOffPending({
          gate: err.gate,
          pendingTitle: nodeTitle,
          retry: async (opts) => {
            await patchGoalNode(nodeId, {
              ...patch,
              ...(opts.demotePillarId ? { demotePillarId: opts.demotePillarId } : {}),
              ...(opts.overrideRationale ? { overrideRationale: opts.overrideRationale } : {}),
            })
            setDrawerMode('inspect')
          },
        })
        return false
      }
      throw err
    }
  }

  const runCreateWithTradeOffGate = async (input: GoalNodeUpsertInput) => {
    try {
      const created = await upsertGoalNode(input)
      if (created) setSelectedId(created.id)
      return true
    } catch (err: unknown) {
      if (err instanceof TradeOffGateError) {
        setTradeOffPending({
          gate: err.gate,
          pendingTitle: input.title,
          retry: async (opts) => {
            const created = await upsertGoalNode({
              ...input,
              ...(opts.demotePillarId ? { demotePillarId: opts.demotePillarId } : {}),
              ...(opts.overrideRationale ? { overrideRationale: opts.overrideRationale } : {}),
            })
            if (created) setSelectedId(created.id)
            setDrawerMode('inspect')
          },
        })
        return false
      }
      throw err
    }
  }

  const handleFormSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (!formTitle.trim() || saving) return
    setSaving(true)
    try {
      const binding = buildBindingFromForm()
      const parentId = formTier === 'core' ? null : formParentId || null
      const estSprintsNum = Math.max(1, Math.min(20, Number(formEstimatedSprints) || 1))
      if (drawerMode === 'edit' && selectedNode) {
        const ok = await runPatchWithTradeOffGate(selectedNode.id, formTitle.trim(), {
          tier: formTier,
          parentId,
          title: formTitle.trim(),
          description: formDescription.trim(),
          status: formStatus,
          ...(formTier === 'pillar' ? { pillarState: formPillarState } : {}),
          ...(formTier === 'milestone' || formTier === 'leaf'
            ? { indicatorType: formIndicatorType }
            : {}),
          visibility: formVisibility,
          dueDate: formDueDate.trim() || null,
          binding,
          likelyFailurePoint: formTier === 'milestone' ? formFailurePoint.trim() : '',
          recoveryRule: formTier === 'milestone' ? formRecoveryRule.trim() : '',
          frictionLevel: formFrictionLevel,
          scheduledDate: formTier === 'leaf' ? formScheduledDate.trim() || null : null,
          estimatedSprints: estSprintsNum,
        })
        if (ok) setDrawerMode('inspect')
      } else {
        const ok = await runCreateWithTradeOffGate({
          tier: formTier,
          parentId,
          title: formTitle.trim(),
          description: formDescription.trim(),
          status: formStatus,
          ...(formTier === 'pillar' ? { pillarState: formPillarState } : {}),
          ...(formTier === 'milestone' || formTier === 'leaf'
            ? { indicatorType: formIndicatorType }
            : {}),
          visibility: formVisibility,
          dueDate: formDueDate.trim() || null,
          binding,
          likelyFailurePoint: formTier === 'milestone' ? formFailurePoint.trim() : '',
          recoveryRule: formTier === 'milestone' ? formRecoveryRule.trim() : '',
          frictionLevel: formFrictionLevel,
          scheduledDate: formTier === 'leaf' ? formScheduledDate.trim() || null : null,
          estimatedSprints: estSprintsNum,
        })
        if (ok) setDrawerMode('inspect')
      }
    } finally {
      setSaving(false)
    }
  }

  const handleDeleteNode = async () => {
    if (!selectedNode) return
    const shouldCascade = selectedNode.childCount > 0 ? cascadeDelete : false
    await deleteGoalNode(selectedNode.id, shouldCascade)
    if (fovealLeafId === selectedNode.id) setFovealLeafId(null)
    setConfirmDelete(false)
    setCascadeDelete(false)
    setSelectedId(null)
  }

  const handleQuickCreateButton = () => {
    if (goalMap.nodes.length === 0) {
      openCreateForm('core', null)
      return
    }
    if (selectedNode) {
      const next = NEXT_TIER[selectedNode.tier]
      if (next) {
        openCreateForm(next, selectedNode.id)
        return
      }
      openCreateForm('leaf', selectedNode.parentId)
      return
    }
    const core = goalMap.nodes.find((n) => n.tier === 'core')
    openCreateForm('pillar', core ? core.id : null)
  }

  const activeLensDef = GOAL_MAP_LENSES.find((l) => l.id === goalMapLens) ?? GOAL_MAP_LENSES[0]

  return (
    <div className="space-y-3" data-testid="goal-mind-map-panel">
      {/* Top Toolbar: Lens Switcher + Summary + Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-[#1f2733] bg-[#11151b] p-3">
        <div className="flex flex-wrap items-center gap-2">
          <div
            role="tablist"
            aria-label="Goal Mind Map lenses"
            className="inline-flex items-center rounded-lg border border-[#1f2733] bg-[#090b0e] p-0.5 text-xs"
          >
            {GOAL_MAP_LENSES.map((lens) => {
              const isActive = goalMapLens === lens.id
              return (
                <button
                  key={lens.id}
                  type="button"
                  role="tab"
                  aria-selected={isActive}
                  disabled={!lens.available}
                  title={lens.description}
                  onClick={() => {
                    if (!lens.available) return
                    if (lens.id === 'focus') {
                      handleToggleFocusLens(true)
                    } else {
                      setFovealLeafId(null)
                      setGoalMapLens(lens.id)
                    }
                  }}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition ${
                    isActive
                      ? 'bg-[#22c58b] text-[#06130e]'
                      : lens.available
                        ? 'text-[#98a4b5] hover:text-[#f3f5f7]'
                        : 'cursor-not-allowed text-[#687588]/70'
                  }`}
                >
                  {lens.id === 'telemetry' ? (
                    <Activity className="h-3 w-3" />
                  ) : lens.id === 'focus' ? (
                    <Focus className="h-3 w-3" />
                  ) : (
                    <Compass className="h-3 w-3" />
                  )}
                  <span>{lens.label}</span>
                  {lens.phaseBadge && (
                    <span className="rounded bg-[#171d26] px-1 py-0.2 text-[9px] font-semibold uppercase text-[#687588]">
                      {lens.phaseBadge}
                    </span>
                  )}
                </button>
              )
            })}
          </div>
          <span className="hidden text-[11px] text-[#687588] xl:inline">
            {activeLensDef.description}
          </span>
        </div>

        {/* Summary KPI Chips */}
        <div className="flex flex-wrap items-center gap-2 text-[11px] tabular-nums">
          <span className="inline-flex items-center gap-1 rounded-full border border-[#1f2733] bg-[#090b0e] px-2.5 py-1 text-[#98a4b5]">
            <Target className="h-3 w-3 text-[#22c58b]" />
            Overall{' '}
            <strong className="text-[#f3f5f7]">
              {Math.round(goalMap.summary.overallProgressPct)}%
            </strong>
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[#1f2733] bg-[#090b0e] px-2.5 py-1 text-[#98a4b5]">
            <span className="inline-flex items-center gap-1 text-[#22c58b]">
              <span className="h-2 w-2 rounded-full bg-[#22c58b]" />
              {goalMap.summary.pillarHealthCounts.green}
            </span>
            <span className="inline-flex items-center gap-1 text-[#e5a54b]">
              <span className="h-2 w-2 rounded-full bg-[#e5a54b]" />
              {goalMap.summary.pillarHealthCounts.amber}
            </span>
            <span className="inline-flex items-center gap-1 text-[#f06464]">
              <span className="h-2 w-2 rounded-full bg-[#f06464]" />
              {goalMap.summary.pillarHealthCounts.red}
            </span>
          </span>
          <span className="inline-flex items-center gap-1 rounded-full border border-[#1f2733] bg-[#090b0e] px-2.5 py-1 text-[#98a4b5]">
            <CheckCircle2 className="h-3 w-3 text-[#22c58b]" />
            {goalMap.summary.completedLeaves}/{goalMap.summary.totalLeaves} actions
          </span>
        </div>

        {/* Action Buttons */}
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => handleToggleFocusLens()}
            aria-pressed={isFovealFocusActive}
            data-testid="focus-lens-toggle"
            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition ${
              isFovealFocusActive
                ? 'border-[#22c58b] bg-[#22c58b]/18 text-[#22c58b]'
                : 'border-[#1f2733] bg-[#090b0e] text-[#98a4b5] hover:border-[#2d3848] hover:text-[#f3f5f7]'
            }`}
          >
            <Eye className="h-3.5 w-3.5" />
            {isFovealFocusActive ? 'Focus Lens On' : 'Focus Lens'}
          </button>
          <button
            type="button"
            onClick={() => {
              setFovealLeafId(null)
              setGoalMapLens(isAlignmentLensActive ? 'telemetry' : 'alignment')
            }}
            aria-pressed={isAlignmentLensActive}
            data-testid="alignment-lens-toggle"
            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition ${
              isAlignmentLensActive
                ? 'border-[#e5a54b] bg-[#e5a54b]/18 text-[#e5a54b]'
                : 'border-[#1f2733] bg-[#090b0e] text-[#98a4b5] hover:border-[#2d3848] hover:text-[#f3f5f7]'
            }`}
          >
            <Compass className="h-3.5 w-3.5" />
            {isAlignmentLensActive ? 'Alignment Lens On' : 'Alignment Lens'}
          </button>
          <button
            type="button"
            onClick={() => setOrphanDrawerOpen(true)}
            data-testid="open-orphan-drawer-btn"
            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
              alignmentAudit.orphanWork.orphanCount > 0
                ? 'border-[#e5a54b]/45 bg-[#e5a54b]/10 text-[#e5a54b] hover:bg-[#e5a54b]/20'
                : 'border-[#1f2733] bg-[#090b0e] text-[#98a4b5] hover:border-[#2d3848] hover:text-[#f3f5f7]'
            }`}
          >
            <Unlink className="h-3.5 w-3.5" />
            Orphans
            <span className="rounded-full bg-[#090b0e]/80 px-1.5 py-0.2 text-[10px] font-bold tabular-nums">
              {alignmentAudit.orphanWork.orphanCount}
            </span>
          </button>
          <button
            type="button"
            onClick={() => setReviewModalOpen(true)}
            data-testid="open-executive-review-btn"
            className="inline-flex items-center gap-1 rounded-lg border border-[#38bdf8]/40 bg-[#38bdf8]/10 px-2.5 py-1.5 text-xs font-medium text-[#38bdf8] transition hover:bg-[#38bdf8]/20"
          >
            <BookOpen className="h-3.5 w-3.5" />
            Exec Review
          </button>
          <button
            type="button"
            onClick={() => {
              void loadGoalMap()
              void loadFocusTelemetry()
              void loadAlignmentAudit()
            }}
            disabled={goalMapLoading || alignmentLoading}
            aria-label="Refresh Goal Mind Map"
            className="flex h-7 w-7 items-center justify-center rounded-lg border border-[#1f2733] bg-[#090b0e] text-[#98a4b5] transition hover:border-[#2d3848] hover:text-[#f3f5f7]"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${goalMapLoading || alignmentLoading ? 'animate-spin text-[#22c58b]' : ''}`}
            />
          </button>
          <button
            type="button"
            onClick={handleQuickCreateButton}
            className="inline-flex items-center gap-1 rounded-lg bg-[#22c58b] px-2.5 py-1.5 text-xs font-semibold text-[#06130e] transition hover:bg-[#1eb37d]"
          >
            <Plus className="h-3.5 w-3.5" />
            Add Node
          </button>
        </div>
      </div>

      {/* Phase 3 HBR Alignment Lens Strategy Banner */}
      {isAlignmentLensActive && (
        <div
          data-testid="alignment-lens-banner"
          className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-[#e5a54b]/45 bg-[#e5a54b]/10 px-3 py-2.5 text-xs"
        >
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 rounded-full bg-[#e5a54b]/20 px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-[#e5a54b]">
              <Compass className="h-3 w-3" />
              HBR Alignment Score: {alignmentAudit.alignmentScore}/100
            </span>
            <span className="text-[11px] tabular-nums text-[#f3f5f7]">
              Branches:{' '}
              <strong>
                {alignmentAudit.branchAllocation.activeCount}/
                {alignmentAudit.branchAllocation.activePillarCap}
              </strong>{' '}
              active · {alignmentAudit.branchAllocation.maintenanceCount} maintenance
            </span>
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                alignmentAudit.indicatorAudit.unwiredLaggingCount > 0
                  ? 'bg-[#e5a54b]/20 text-[#e5a54b]'
                  : 'bg-[#22c58b]/15 text-[#22c58b]'
              }`}
            >
              {alignmentAudit.indicatorAudit.unwiredLaggingCount} unwired lagging goal
              {alignmentAudit.indicatorAudit.unwiredLaggingCount === 1 ? '' : 's'}
            </span>
            {alignmentAudit.branchAllocation.overallocatedPillars.length > 0 && (
              <span className="rounded-full bg-[#f06464]/20 px-2 py-0.5 text-[10px] font-semibold text-[#f06464]">
                {alignmentAudit.branchAllocation.overallocatedPillars.length} over-allocated branch
                {alignmentAudit.branchAllocation.overallocatedPillars.length === 1 ? '' : 'es'}
              </span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setOrphanDrawerOpen(true)}
              className="rounded-lg border border-[#e5a54b]/45 bg-[#090b0e] px-2.5 py-1 text-[11px] font-semibold text-[#e5a54b] hover:bg-[#11151b]"
            >
              Review {alignmentAudit.orphanWork.orphanCount} Orphan Todo
              {alignmentAudit.orphanWork.orphanCount === 1 ? '' : 's'}
            </button>
            <button
              type="button"
              onClick={() => setReviewModalOpen(true)}
              className="rounded-lg bg-[#38bdf8] px-2.5 py-1 text-[11px] font-semibold text-[#06130e] hover:opacity-90"
            >
              Quarterly Review
            </button>
          </div>
        </div>
      )}

      {/* Huberman Ultradian Guardrail Banner */}
      <div
        data-testid="ultradian-guardrail-banner"
        data-load-status={focusTelemetry.targetDayLoad.loadStatus}
        className={`flex flex-wrap items-center justify-between gap-2.5 rounded-xl border px-3 py-2 text-xs ${
          focusTelemetry.targetDayLoad.loadStatus === 'overloaded'
            ? 'border-[#f06464]/50 bg-[#f06464]/10'
            : focusTelemetry.targetDayLoad.loadStatus === 'caution'
              ? 'border-[#e5a54b]/50 bg-[#e5a54b]/10'
              : 'border-[#1f2733] bg-[#11151b]'
        }`}
      >
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${
              focusTelemetry.targetDayLoad.loadStatus === 'overloaded'
                ? 'bg-[#f06464]/20 text-[#f06464]'
                : focusTelemetry.targetDayLoad.loadStatus === 'caution'
                  ? 'bg-[#e5a54b]/20 text-[#e5a54b]'
                  : 'bg-[#22c58b]/15 text-[#22c58b]'
            }`}
          >
            <Brain className="h-3 w-3" />
            Ultradian Load:{' '}
            {focusTelemetry.targetDayLoad.deepCognitiveBouts}/3 deep bouts
          </span>
          <span className="text-[11px] tabular-nums text-[#98a4b5]">
            {focusTelemetry.targetDayLoad.focusMinutes}m focused today ·{' '}
            {focusTelemetry.targetDayLoad.brainWorkouts} workout
            {focusTelemetry.targetDayLoad.brainWorkouts === 1 ? '' : 's'}
          </span>
          {focusTelemetry.summary.avgEffortRpe !== null && (
            <span className="hidden text-[11px] tabular-nums text-[#687588] sm:inline">
              · Avg RPE {focusTelemetry.summary.avgEffortRpe}/10
            </span>
          )}
        </div>
        {focusTelemetry.targetDayLoad.nudge && (
          <p
            data-testid="ultradian-recovery-nudge"
            className={`text-[11px] font-medium ${
              focusTelemetry.targetDayLoad.loadStatus === 'overloaded'
                ? 'text-[#f06464]'
                : 'text-[#e5a54b]'
            }`}
          >
            {focusTelemetry.targetDayLoad.nudge}
          </p>
        )}
      </div>

      {/* Main Split: Interactive Spatial Canvas + Click-to-Inspect Side Drawer */}
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
        {/* Radial Canvas */}
        <div className="relative overflow-hidden rounded-2xl border border-[#1f2733] bg-[#090b0e] lg:col-span-8">
          {/* Canvas Zoom / Pan Toolbar */}
          <div className="pointer-events-auto absolute right-3 top-3 z-20 flex items-center gap-1 rounded-xl border border-[#1f2733] bg-[#11151b]/95 p-1 backdrop-blur-xs">
            <button
              type="button"
              onClick={() => zoomBy(0.85)}
              aria-label="Zoom out"
              className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26] hover:text-[#f3f5f7]"
            >
              <ZoomOut className="h-3.5 w-3.5" />
            </button>
            <span
              data-testid="goal-map-zoom-level"
              className="min-w-[40px] text-center text-[11px] font-medium tabular-nums text-[#98a4b5]"
            >
              {Math.round(transform.scale * 100)}%
            </span>
            <button
              type="button"
              onClick={() => zoomBy(1.18)}
              aria-label="Zoom in"
              className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26] hover:text-[#f3f5f7]"
            >
              <ZoomIn className="h-3.5 w-3.5" />
            </button>
            <div className="mx-0.5 h-4 w-px bg-[#1f2733]" />
            <button
              type="button"
              onClick={fitView}
              aria-label="Fit graph to view"
              title="Fit graph"
              className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26] hover:text-[#f3f5f7]"
            >
              <Maximize2 className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={resetView}
              aria-label="Reset view"
              title="Reset view"
              className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26] hover:text-[#f3f5f7]"
            >
              <RotateCcw className="h-3.5 w-3.5" />
            </button>
          </div>

          {/* Tier Legend */}
          <div className="pointer-events-none absolute bottom-3 left-3 z-20 hidden items-center gap-2 rounded-lg border border-[#1f2733] bg-[#11151b]/90 px-2.5 py-1 text-[10px] text-[#687588] sm:flex">
            <span className="text-[#38bdf8]">● North Star</span>
            <span>→</span>
            <span className="text-[#22c58b]">● Pillars</span>
            <span>→</span>
            <span className="text-[#e5a54b]">● Milestones</span>
            <span>→</span>
            <span className="text-[#98a4b5]">● Actions</span>
            <span className="ml-1 border-l border-[#1f2733] pl-2">Drag to pan · Scroll to zoom</span>
          </div>

          {goalMap.nodes.length === 0 ? (
            <div className="flex h-[480px] flex-col items-center justify-center p-8 text-center sm:h-[580px]">
              <div className="flex h-12 w-12 items-center justify-center rounded-2xl border border-[#38bdf8]/30 bg-[#38bdf8]/10 text-[#38bdf8]">
                <Compass className="h-6 w-6" />
              </div>
              <h3 className="mt-3 text-base font-semibold text-[#f3f5f7]">
                Build Your Living Goal Mind Map
              </h3>
              <p className="mt-1 max-w-sm text-xs text-[#687588]">
                Anchor a 1–3 year North Star at the center, branch into Wealth, Health &amp; Craft
                pillars, and wire Milestones directly to live Arca ledgers, workouts &amp; todos.
              </p>
              <button
                type="button"
                onClick={() => openCreateForm('core', null)}
                className="mt-4 inline-flex items-center gap-1.5 rounded-xl bg-[#22c58b] px-4 py-2 text-xs font-semibold text-[#06130e] hover:bg-[#1eb37d]"
              >
                <Sparkles className="h-3.5 w-3.5" />
                Create North Star
              </button>
            </div>
          ) : (
            <div
              ref={canvasRef}
              onPointerDown={handlePointerDown}
              onPointerMove={handlePointerMove}
              onPointerUp={handlePointerUp}
              onPointerCancel={handlePointerUp}
              onWheel={handleWheel}
              style={{
                backgroundImage:
                  'radial-gradient(rgba(104, 117, 136, 0.16) 1px, transparent 1px)',
                backgroundSize: '24px 24px',
              }}
              className={`relative h-[480px] w-full touch-none select-none overflow-hidden sm:h-[580px] ${
                dragging ? 'cursor-grabbing' : 'cursor-grab'
              }`}
              data-testid="goal-map-canvas"
            >
              {/* Transformed World Plane */}
              <div
                style={{
                  transform: `translate(${transform.tx}px, ${transform.ty}px) scale(${transform.scale})`,
                  transformOrigin: '0 0',
                }}
                className="absolute left-0 top-0"
              >
                {/* Guide Rings + Bezier Edges SVG */}
                <svg
                  className="pointer-events-none overflow-visible"
                  width={1}
                  height={1}
                  aria-hidden="true"
                >
                  {[TIER_RADII.pillar, TIER_RADII.milestone, TIER_RADII.leaf].map((r) => (
                    <circle
                      key={r}
                      cx={0}
                      cy={0}
                      r={r}
                      fill="none"
                      stroke="#1f2733"
                      strokeDasharray="4 6"
                      strokeWidth={1}
                      opacity={0.75}
                    />
                  ))}
                  {layout.edges.map((edge) => {
                    const targetNode = goalMap.nodes.find((n) => n.id === edge.targetId)
                    const isActiveFocusEdge =
                      isFovealFocusActive &&
                      activeFocusPathIds.has(edge.sourceId) &&
                      activeFocusPathIds.has(edge.targetId)
                    const isPeripheralEdge = isFovealFocusActive && !isActiveFocusEdge
                    const isSelectedEdge =
                      isActiveFocusEdge ||
                      selectedId === edge.sourceId ||
                      selectedId === edge.targetId
                    const edgeStroke = isActiveFocusEdge
                      ? '#22c58b'
                      : isSelectedEdge
                        ? HEALTH_STYLE[targetNode?.health ?? 'neutral'].stroke
                        : '#2a3546'
                    return (
                      <path
                        key={edge.id}
                        d={edge.path}
                        fill="none"
                        stroke={edgeStroke}
                        strokeWidth={isActiveFocusEdge ? 2.8 : isSelectedEdge ? 2.4 : 1.5}
                        opacity={
                          isPeripheralEdge
                            ? 0.12
                            : targetNode?.tier === 'leaf' && targetNode.telemetry.isCompleted
                              ? 0.35
                              : isSelectedEdge
                                ? 0.95
                                : 0.65
                        }
                      />
                    )
                  })}
                </svg>

                {/* Positioned Interactive Nodes */}
                {layout.nodes.map((pn) => {
                  const { node } = pn
                  const isSelected = selectedId === node.id
                  const hStyle = HEALTH_STYLE[node.health]
                  const isCompletedLeaf =
                    node.tier === 'leaf' &&
                    (node.telemetry.isCompleted || node.status === 'completed')
                  const hasWarning = Boolean(node.binding && !node.telemetry.resolved)
                  const isPeripheral = isFovealFocusActive && !activeFocusPathIds.has(node.id)
                  const fovealState = isFovealFocusActive
                    ? isPeripheral
                      ? 'peripheral'
                      : 'active'
                    : 'normal'
                  const peripheralClasses = isPeripheral
                    ? 'opacity-20 blur-[2px] pointer-events-none'
                    : ''

                  const commonStyle = {
                    left: `${pn.x}px`,
                    top: `${pn.y}px`,
                    width: `${pn.width}px`,
                    transform: 'translate(-50%, -50%)',
                  }

                  if (node.tier === 'core') {
                    return (
                      <button
                        key={node.id}
                        type="button"
                        data-testid={`goal-node-${node.id}`}
                        data-tier="core"
                        data-health={node.health}
                        data-foveal-state={fovealState}
                        style={commonStyle}
                        onClick={() => {
                          setSelectedId(node.id)
                          setFovealLeafId(null)
                          if (goalMapLens === 'focus') setGoalMapLens('telemetry')
                          setConfirmDelete(false)
                          setEditingPremortem(false)
                          setDrawerMode('inspect')
                        }}
                        aria-label={`North Star: ${node.title}`}
                        className={`absolute rounded-2xl border-2 bg-[#11151b]/95 p-3 text-left shadow-[0_0_40px_rgba(56,189,248,0.16)] transition focus:outline-none focus:ring-2 focus:ring-[#38bdf8] ${
                          isSelected
                            ? 'border-[#38bdf8] ring-2 ring-[#38bdf8]/40'
                            : 'border-[#38bdf8]/55 hover:border-[#38bdf8]'
                        } ${peripheralClasses}`}
                      >
                        <div className="flex items-center justify-between gap-1.5">
                          <span className="inline-flex items-center gap-1 rounded-full bg-[#38bdf8]/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-[#38bdf8]">
                            <Sparkles className="h-2.5 w-2.5" />
                            North Star
                          </span>
                          {node.telemetry.progressPct !== null && (
                            <span className="text-xs font-semibold tabular-nums text-[#38bdf8]">
                              {Math.round(node.telemetry.progressPct)}%
                            </span>
                          )}
                        </div>
                        <p className="mt-1.5 line-clamp-2 text-xs font-semibold leading-snug text-[#f3f5f7]">
                          {node.title}
                        </p>
                        {node.telemetry.visionExcerpt && (
                          <p className="mt-1 line-clamp-1 text-[10px] text-[#98a4b5]">
                            {node.telemetry.visionExcerpt}
                          </p>
                        )}
                      </button>
                    )
                  }

                  if (node.tier === 'pillar') {
                    const isMaintenance = node.pillarState === 'maintenance'
                    const isOverallocated =
                      overallocatedPillarIds.has(node.id) ||
                      (isAlignmentLensActive &&
                        !isMaintenance &&
                        alignmentAudit.branchAllocation.overCap)
                    return (
                      <button
                        key={node.id}
                        type="button"
                        data-testid={`goal-node-${node.id}`}
                        data-tier="pillar"
                        data-health={node.health}
                        data-pillar-state={node.pillarState ?? 'active'}
                        data-overallocated={isOverallocated ? 'true' : 'false'}
                        data-foveal-state={fovealState}
                        style={commonStyle}
                        onClick={() => {
                          setSelectedId(node.id)
                          setFovealLeafId(null)
                          if (goalMapLens === 'focus') setGoalMapLens('telemetry')
                          setConfirmDelete(false)
                          setEditingPremortem(false)
                          setDrawerMode('inspect')
                        }}
                        aria-label={`Pillar: ${node.title} (${hStyle.label})`}
                        className={`absolute flex items-center gap-2.5 rounded-2xl border-2 bg-[#11151b]/95 px-3 py-2.5 text-left transition focus:outline-none focus:ring-2 focus:ring-[#22c58b] ${
                          isAlignmentLensActive && isOverallocated
                            ? 'border-[#f06464] ring-2 ring-[#f06464]/45 shadow-[0_0_24px_rgba(240,100,100,0.28)]'
                            : isMaintenance
                              ? 'border-dashed border-[#687588]/70 opacity-75 hover:opacity-95'
                              : isSelected
                                ? `${hStyle.border} ring-2 ring-white/20`
                                : `${hStyle.border} hover:bg-[#151b24]`
                        } ${peripheralClasses}`}
                      >
                        <div className="relative flex items-center justify-center">
                          <ProgressRing
                            pct={node.telemetry.progressPct}
                            stroke={isMaintenance ? '#687588' : hStyle.stroke}
                            size={40}
                            strokeWidth={4}
                          />
                          <span
                            className={`absolute text-[10px] font-bold tabular-nums ${
                              isMaintenance ? 'text-[#98a4b5]' : hStyle.text
                            }`}
                          >
                            {node.telemetry.progressPct !== null
                              ? `${Math.round(node.telemetry.progressPct)}%`
                              : '—'}
                          </span>
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1">
                            <span className="truncate text-xs font-semibold text-[#f3f5f7]">
                              {node.title}
                            </span>
                          </div>
                          <div className="mt-1 flex flex-wrap items-center gap-1">
                            {isMaintenance ? (
                              <span className="inline-flex items-center rounded-full bg-[#171d26] px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-[#98a4b5]">
                                Maintenance
                              </span>
                            ) : (
                              <span
                                className={`inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider ${hStyle.bg} ${hStyle.text}`}
                              >
                                <span
                                  className="h-1.5 w-1.5 rounded-full"
                                  style={{ backgroundColor: hStyle.stroke }}
                                />
                                {hStyle.label}
                              </span>
                            )}
                            {isAlignmentLensActive && isOverallocated && (
                              <span className="inline-flex items-center gap-0.5 rounded-full bg-[#f06464]/20 px-1.5 py-0.5 text-[9px] font-semibold uppercase text-[#f06464]">
                                <AlertTriangle className="h-2.5 w-2.5" />
                                Cap Risk
                              </span>
                            )}
                          </div>
                        </div>
                      </button>
                    )
                  }

                  if (node.tier === 'milestone') {
                    const isUnwiredLagging = unwiredLaggingIds.has(node.id)
                    const highlightAmber = isAlignmentLensActive && isUnwiredLagging
                    return (
                      <button
                        key={node.id}
                        type="button"
                        data-testid={`goal-node-${node.id}`}
                        data-tier="milestone"
                        data-health={node.health}
                        data-indicator-type={node.indicatorType ?? 'lagging'}
                        data-unwired-lagging={isUnwiredLagging ? 'true' : 'false'}
                        data-foveal-state={fovealState}
                        style={commonStyle}
                        onClick={() => {
                          setSelectedId(node.id)
                          setFovealLeafId(null)
                          if (goalMapLens === 'focus') setGoalMapLens('telemetry')
                          setConfirmDelete(false)
                          setEditingPremortem(false)
                          setDrawerMode('inspect')
                        }}
                        aria-label={`Milestone: ${node.title}${
                          node.telemetry.progressPct !== null
                            ? `, ${Math.round(node.telemetry.progressPct)}%`
                            : ''
                        }`}
                        className={`absolute flex items-center gap-2 rounded-xl border bg-[#11151b]/95 px-2.5 py-2 text-left transition focus:outline-none focus:ring-2 focus:ring-[#22c58b] ${
                          highlightAmber
                            ? 'border-[#e5a54b] ring-2 ring-[#e5a54b]/50 shadow-[0_0_24px_rgba(229,165,75,0.32)]'
                            : isSelected
                              ? 'border-[#22c58b] ring-2 ring-[#22c58b]/30'
                              : 'border-[#263142] hover:border-[#3b4b63]'
                        } ${peripheralClasses}`}
                      >
                        <div className="relative flex items-center justify-center">
                          <ProgressRing
                            pct={node.telemetry.progressPct}
                            stroke={highlightAmber ? '#e5a54b' : hStyle.stroke}
                            size={34}
                            strokeWidth={3.2}
                          />
                          <span className="absolute text-[9px] font-bold tabular-nums text-[#f3f5f7]">
                            {node.telemetry.progressPct !== null
                              ? `${Math.round(node.telemetry.progressPct)}%`
                              : '·'}
                          </span>
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1">
                            <p className="truncate text-[11px] font-semibold text-[#f3f5f7]">
                              {node.title}
                            </p>
                            {hasWarning && (
                              <AlertTriangle className="h-3 w-3 shrink-0 text-[#f06464]" />
                            )}
                            {Boolean(node.recoveryRule?.trim()) &&
                              (node.health === 'amber' || node.health === 'red') && (
                                <ShieldAlert
                                  aria-label="Recovery rule active"
                                  className="h-3 w-3 shrink-0 text-[#e5a54b]"
                                />
                              )}
                          </div>
                          {highlightAmber ? (
                            <p className="mt-0.5 truncate text-[10px] font-semibold text-[#e5a54b]">
                              Amber · Unwired Lagging
                            </p>
                          ) : (
                            node.telemetry.displayValue && (
                              <p className="mt-0.5 truncate text-[10px] tabular-nums text-[#98a4b5]">
                                {node.telemetry.displayValue}
                              </p>
                            )
                          )}
                        </div>
                      </button>
                    )
                  }

                  // Leaf Node — selecting enters Foveal Focus Mode
                  return (
                    <button
                      key={node.id}
                      type="button"
                      data-testid={`goal-node-${node.id}`}
                      data-tier="leaf"
                      data-completed={isCompletedLeaf ? 'true' : 'false'}
                      data-foveal-state={fovealState}
                      style={commonStyle}
                      onClick={() => {
                        setSelectedId(node.id)
                        setFovealLeafId(node.id)
                        setGoalMapLens('focus')
                        setConfirmDelete(false)
                        setEditingPremortem(false)
                        setDrawerMode('inspect')
                      }}
                      aria-label={`Action: ${node.title}${isCompletedLeaf ? ' (completed)' : ''}`}
                      className={`absolute flex items-center gap-2 rounded-full border px-3 py-1.5 text-left transition focus:outline-none focus:ring-2 focus:ring-[#22c58b] ${
                        isCompletedLeaf
                          ? 'border-[#1f2733] bg-[#0d1015]/80 opacity-50 hover:opacity-75'
                          : isSelected
                            ? 'border-[#22c58b] bg-[#11151b] ring-2 ring-[#22c58b]/30 shadow-[0_0_24px_rgba(34,197,139,0.22)]'
                            : 'border-[#263142] bg-[#11151b]/95 hover:border-[#3b4b63]'
                      } ${peripheralClasses}`}
                    >
                      {isCompletedLeaf ? (
                        <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[#22c58b]" />
                      ) : (
                        <Circle className="h-3.5 w-3.5 shrink-0 text-[#687588]" />
                      )}
                      <span
                        className={`truncate text-[11px] font-medium ${
                          isCompletedLeaf ? 'text-[#98a4b5] line-through' : 'text-[#f3f5f7]'
                        }`}
                      >
                        {node.title}
                      </span>
                    </button>
                  )
                })}
              </div>
            </div>
          )}
        </div>

        {/* Click-to-Inspect Side Drawer / Inline Node Editor */}
        <aside
          aria-label="Goal node inspector"
          className="rounded-2xl border border-[#1f2733] bg-[#11151b] p-4 lg:col-span-4"
        >
          {drawerMode === 'create' || drawerMode === 'edit' ? (
            <form onSubmit={(e) => void handleFormSubmit(e)} className="space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-[#f3f5f7]">
                  {drawerMode === 'edit' ? 'Edit Goal Node' : 'New Goal Node'}
                </h3>
                <button
                  type="button"
                  onClick={() => setDrawerMode('inspect')}
                  aria-label="Cancel node form"
                  className="rounded-lg p-1 text-[#687588] hover:bg-[#171d26] hover:text-[#f3f5f7]"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label htmlFor="gm-tier" className="block text-[11px] font-medium text-[#98a4b5]">
                    Tier
                  </label>
                  <select
                    id="gm-tier"
                    value={formTier}
                    onChange={(e) => {
                      const nextTier = e.target.value as GoalNodeTier
                      setFormTier(nextTier)
                      if (nextTier === 'core') {
                        setFormParentId('')
                      } else {
                        const allowed = ALLOWED_PARENT_TIERS[nextTier]
                        const currentValid = goalMap.nodes.some(
                          (n) => n.id === formParentId && allowed.includes(n.tier),
                        )
                        if (!currentValid) {
                          const firstMatch = goalMap.nodes.find((n) => allowed.includes(n.tier))
                          setFormParentId(firstMatch?.id ?? '')
                        }
                      }
                    }}
                    className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                  >
                    <option value="core">North Star (Core)</option>
                    <option value="pillar">Pillar</option>
                    <option value="milestone">Milestone</option>
                    <option value="leaf">Action (Leaf)</option>
                  </select>
                </div>

                <div>
                  <label htmlFor="gm-parent" className="block text-[11px] font-medium text-[#98a4b5]">
                    Parent Node
                  </label>
                  <select
                    id="gm-parent"
                    value={formParentId}
                    disabled={formTier === 'core'}
                    onChange={(e) => setFormParentId(e.target.value)}
                    required={formTier === 'milestone' || formTier === 'leaf'}
                    className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs text-[#f3f5f7] disabled:opacity-40"
                  >
                    {(formTier === 'core' || formTier === 'pillar') && (
                      <option value="">None (Top-level)</option>
                    )}
                    {validParentsForForm.map((p) => (
                      <option key={p.id} value={p.id}>
                        [{TIER_LABEL[p.tier]}] {p.title}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div>
                <label htmlFor="gm-title" className="block text-[11px] font-medium text-[#98a4b5]">
                  Title
                </label>
                <input
                  id="gm-title"
                  type="text"
                  required
                  value={formTitle}
                  onChange={(e) => setFormTitle(e.target.value)}
                  placeholder={
                    formTier === 'core'
                      ? 'e.g. 2028 Financial Freedom'
                      : formTier === 'pillar'
                        ? 'e.g. Wealth, Health, Craft'
                        : formTier === 'milestone'
                          ? 'e.g. £20k ISA Contribution'
                          : 'e.g. Automate monthly ISA transfer'
                  }
                  className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>

              <div>
                <label htmlFor="gm-desc" className="block text-[11px] font-medium text-[#98a4b5]">
                  Description
                </label>
                <textarea
                  id="gm-desc"
                  rows={2}
                  value={formDescription}
                  onChange={(e) => setFormDescription(e.target.value)}
                  placeholder="Why this matters or how progress is measured..."
                  className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>

              <div className="grid grid-cols-3 gap-2">
                <div>
                  <label htmlFor="gm-status" className="block text-[11px] font-medium text-[#98a4b5]">
                    Status
                  </label>
                  <select
                    id="gm-status"
                    value={formStatus}
                    onChange={(e) => setFormStatus(e.target.value as GoalNodeStatus)}
                    className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2 py-1.5 text-xs text-[#f3f5f7]"
                  >
                    <option value="active">Active</option>
                    <option value="completed">Completed</option>
                    <option value="paused">Paused</option>
                  </select>
                </div>

                <div>
                  <label htmlFor="gm-due" className="block text-[11px] font-medium text-[#98a4b5]">
                    Target Date
                  </label>
                  <input
                    id="gm-due"
                    type="date"
                    value={formDueDate}
                    onChange={(e) => setFormDueDate(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2 py-1.5 text-xs text-[#f3f5f7]"
                  />
                </div>

                <div>
                  <label htmlFor="gm-vis" className="block text-[11px] font-medium text-[#98a4b5]">
                    Scope
                  </label>
                  <select
                    id="gm-vis"
                    value={formVisibility}
                    onChange={(e) => setFormVisibility(e.target.value as BrainVisibility)}
                    className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2 py-1.5 text-xs text-[#f3f5f7]"
                  >
                    <option value="solo">Solo</option>
                    <option value="household">Household</option>
                  </select>
                </div>
              </div>

              {/* Phase 3: Porter Pillar State Selector */}
              {formTier === 'pillar' && (
                <div>
                  <label
                    htmlFor="gm-pillar-state"
                    className="block text-[11px] font-medium text-[#98a4b5]"
                  >
                    Branch State (Porter Cap: 3 Active)
                  </label>
                  <select
                    id="gm-pillar-state"
                    value={formPillarState}
                    onChange={(e) => setFormPillarState(e.target.value as GoalPillarState)}
                    className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                  >
                    <option value="active">Active (Primary Focus)</option>
                    <option value="maintenance">Maintenance Mode</option>
                    <option value="archived">Archived</option>
                  </select>
                </div>
              )}

              {/* Phase 3: Leading vs Lagging Indicator Type for Milestones */}
              {formTier === 'milestone' && (
                <div>
                  <label
                    htmlFor="gm-indicator-type"
                    className="block text-[11px] font-medium text-[#98a4b5]"
                  >
                    Indicator Classification (HBR Audit)
                  </label>
                  <select
                    id="gm-indicator-type"
                    value={formIndicatorType}
                    onChange={(e) => setFormIndicatorType(e.target.value as GoalIndicatorType)}
                    className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                  >
                    <option value="lagging">Lagging Outcome (requires leading Leaf Node)</option>
                    <option value="leading">Leading Indicator (controllable input)</option>
                    <option value="unclassified">Unclassified</option>
                  </select>
                </div>
              )}

              {/* Foreshadowing Failure Protocol (Pre-Mortem) for Milestone Nodes */}
              {formTier === 'milestone' && (
                <div
                  data-testid="milestone-premortem-form-section"
                  className="space-y-2.5 rounded-xl border border-[#e5a54b]/35 bg-[#090b0e] p-3"
                >
                  <div className="flex items-center gap-1.5 text-[11px] font-semibold text-[#e5a54b]">
                    <ShieldAlert className="h-3.5 w-3.5" />
                    Foreshadowing Failure (Pre-Mortem)
                  </div>
                  <div>
                    <label htmlFor="gm-failure-point" className="block text-[11px] text-[#98a4b5]">
                      What is the most likely point of failure?
                    </label>
                    <textarea
                      id="gm-failure-point"
                      rows={2}
                      value={formFailurePoint}
                      onChange={(e) => setFormFailurePoint(e.target.value)}
                      placeholder="e.g. Late evening fatigue causes skipped training sessions..."
                      className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#e5a54b]"
                    />
                  </div>
                  <div>
                    <label htmlFor="gm-recovery-rule" className="block text-[11px] text-[#98a4b5]">
                      What is your immediate recovery rule when this happens?
                    </label>
                    <textarea
                      id="gm-recovery-rule"
                      rows={2}
                      value={formRecoveryRule}
                      onChange={(e) => setFormRecoveryRule(e.target.value)}
                      placeholder="e.g. Switch immediately to a 25m morning floor session before 08:30..."
                      className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#e5a54b]"
                    />
                  </div>
                </div>
              )}

              {/* Ultradian Friction & Scheduling for Leaf Nodes */}
              {formTier === 'leaf' && (
                <div className="space-y-2 rounded-xl border border-[#1f2733] bg-[#090b0e] p-3">
                  <div className="flex items-center gap-1.5 text-[11px] font-semibold text-[#a855f7]">
                    <Brain className="h-3.5 w-3.5" />
                    Ultradian Effort &amp; Scheduling
                  </div>
                  <div className="grid grid-cols-3 gap-2">
                    <div>
                      <label htmlFor="gm-friction" className="block text-[10px] text-[#98a4b5]">
                        Friction
                      </label>
                      <select
                        id="gm-friction"
                        value={formFrictionLevel}
                        onChange={(e) => setFormFrictionLevel(e.target.value as GoalFrictionLevel)}
                        className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs text-[#f3f5f7]"
                      >
                        <option value="low">Low</option>
                        <option value="medium">Medium</option>
                        <option value="high">High</option>
                      </select>
                    </div>
                    <div>
                      <label htmlFor="gm-scheduled" className="block text-[10px] text-[#98a4b5]">
                        Scheduled Day
                      </label>
                      <input
                        id="gm-scheduled"
                        type="date"
                        value={formScheduledDate}
                        onChange={(e) => setFormScheduledDate(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs text-[#f3f5f7]"
                      />
                    </div>
                    <div>
                      <label htmlFor="gm-est-sprints" className="block text-[10px] text-[#98a4b5]">
                        Est. Sprints
                      </label>
                      <input
                        id="gm-est-sprints"
                        type="number"
                        min={1}
                        max={20}
                        value={formEstimatedSprints}
                        onChange={(e) => setFormEstimatedSprints(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs text-[#f3f5f7]"
                      />
                    </div>
                  </div>
                </div>
              )}

              {/* Live Telemetry Binding Editor */}
              <div className="space-y-2.5 rounded-xl border border-[#1f2733] bg-[#090b0e] p-3">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold text-[#38bdf8]">
                  <Link2 className="h-3.5 w-3.5" />
                  Live Telemetry Binding
                </div>

                <div>
                  <label htmlFor="gm-bind-kind" className="block text-[11px] text-[#98a4b5]">
                    Data Source
                  </label>
                  <select
                    id="gm-bind-kind"
                    value={formBindingKind}
                    onChange={(e) => {
                      const next = e.target.value as GoalBindingKind | ''
                      setFormBindingKind(next)
                      setFormEntityId('')
                      if (next === 'workout_pr') setFormMetric('max_weight_kg')
                      if (next === 'workout_metric') setFormMetric('workouts_7d')
                    }}
                    className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                  >
                    <option value="">None (Manual / Child Rollup)</option>
                    {Object.entries(BINDING_KIND_LABELS).map(([k, lbl]) => (
                      <option key={k} value={k}>
                        {lbl}
                      </option>
                    ))}
                  </select>
                </div>

                {formBindingKind === 'financial_goal' && (
                  <div>
                    <label htmlFor="gm-bind-goal" className="block text-[11px] text-[#98a4b5]">
                      Financial Goal
                    </label>
                    <select
                      id="gm-bind-goal"
                      value={formEntityId}
                      onChange={(e) => setFormEntityId(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                    >
                      <option value="">Select a financial goal…</option>
                      {goals.map((g) => (
                        <option key={g.id} value={g.id}>
                          {g.title}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                {formBindingKind === 'account' && (
                  <>
                    <div>
                      <label htmlFor="gm-bind-acc" className="block text-[11px] text-[#98a4b5]">
                        Account
                      </label>
                      <select
                        id="gm-bind-acc"
                        value={formEntityId}
                        onChange={(e) => setFormEntityId(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                      >
                        <option value="">Select an account…</option>
                        {allAccounts.map((a) => (
                          <option key={a.id} value={a.id}>
                            {a.name} ({a.currency})
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="grid grid-cols-3 gap-2">
                      <div className="col-span-2">
                        <label htmlFor="gm-bind-target" className="block text-[11px] text-[#98a4b5]">
                          Target Balance
                        </label>
                        <input
                          id="gm-bind-target"
                          type="number"
                          min="1"
                          step="any"
                          value={formTargetValue}
                          onChange={(e) => setFormTargetValue(e.target.value)}
                          placeholder="20000"
                          className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                        />
                      </div>
                      <div>
                        <label htmlFor="gm-bind-curr" className="block text-[11px] text-[#98a4b5]">
                          Currency
                        </label>
                        <select
                          id="gm-bind-curr"
                          value={formBindingCurrency}
                          onChange={(e) => setFormBindingCurrency(e.target.value as CurrencyCode)}
                          className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs text-[#f3f5f7]"
                        >
                          <option value="GBP">GBP</option>
                          <option value="USD">USD</option>
                          <option value="INR">INR</option>
                        </select>
                      </div>
                    </div>
                  </>
                )}

                {formBindingKind === 'portfolio' && (
                  <>
                    <div>
                      <label htmlFor="gm-bind-port" className="block text-[11px] text-[#98a4b5]">
                        Portfolio
                      </label>
                      <select
                        id="gm-bind-port"
                        value={formEntityId}
                        onChange={(e) => setFormEntityId(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                      >
                        <option value="">Select a portfolio…</option>
                        {portfolios.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name} ({p.broker})
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="grid grid-cols-3 gap-2">
                      <div className="col-span-2">
                        <label htmlFor="gm-bind-target" className="block text-[11px] text-[#98a4b5]">
                          Target Value
                        </label>
                        <input
                          id="gm-bind-target"
                          type="number"
                          min="1"
                          step="any"
                          value={formTargetValue}
                          onChange={(e) => setFormTargetValue(e.target.value)}
                          placeholder="50000"
                          className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                        />
                      </div>
                      <div>
                        <label htmlFor="gm-bind-curr" className="block text-[11px] text-[#98a4b5]">
                          Currency
                        </label>
                        <select
                          id="gm-bind-curr"
                          value={formBindingCurrency}
                          onChange={(e) => setFormBindingCurrency(e.target.value as CurrencyCode)}
                          className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs text-[#f3f5f7]"
                        >
                          <option value="GBP">GBP</option>
                          <option value="USD">USD</option>
                          <option value="INR">INR</option>
                        </select>
                      </div>
                    </div>
                  </>
                )}

                {formBindingKind === 'net_worth' && (
                  <div className="grid grid-cols-3 gap-2">
                    <div className="col-span-2">
                      <label htmlFor="gm-bind-target" className="block text-[11px] text-[#98a4b5]">
                        Target Net Worth
                      </label>
                      <input
                        id="gm-bind-target"
                        type="number"
                        min="1"
                        step="any"
                        value={formTargetValue}
                        onChange={(e) => setFormTargetValue(e.target.value)}
                        placeholder="250000"
                        className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                      />
                    </div>
                    <div>
                      <label htmlFor="gm-bind-curr" className="block text-[11px] text-[#98a4b5]">
                        Currency
                      </label>
                      <select
                        id="gm-bind-curr"
                        value={formBindingCurrency}
                        onChange={(e) => setFormBindingCurrency(e.target.value as CurrencyCode)}
                        className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs text-[#f3f5f7]"
                      >
                        <option value="GBP">GBP</option>
                        <option value="USD">USD</option>
                        <option value="INR">INR</option>
                      </select>
                    </div>
                  </div>
                )}

                {formBindingKind === 'workout_pr' && (
                  <>
                    <div>
                      <label htmlFor="gm-bind-ex" className="block text-[11px] text-[#98a4b5]">
                        Exercise Name
                      </label>
                      <input
                        id="gm-bind-ex"
                        type="text"
                        list="gm-exercise-list"
                        value={formExerciseName}
                        onChange={(e) => setFormExerciseName(e.target.value)}
                        placeholder="e.g. Bench Press"
                        className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                      />
                      <datalist id="gm-exercise-list">
                        {brainWorkoutStats.exercise_prs.map((pr) => (
                          <option key={pr.exercise} value={pr.exercise} />
                        ))}
                      </datalist>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label htmlFor="gm-bind-metric" className="block text-[11px] text-[#98a4b5]">
                          Metric
                        </label>
                        <select
                          id="gm-bind-metric"
                          value={formMetric}
                          onChange={(e) => setFormMetric(e.target.value as GoalBindingMetric)}
                          className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs text-[#f3f5f7]"
                        >
                          <option value="max_weight_kg">Max Weight (kg)</option>
                          <option value="max_distance_km">Max Distance (km)</option>
                        </select>
                      </div>
                      <div>
                        <label htmlFor="gm-bind-target" className="block text-[11px] text-[#98a4b5]">
                          Target
                        </label>
                        <input
                          id="gm-bind-target"
                          type="number"
                          min="0.1"
                          step="any"
                          value={formTargetValue}
                          onChange={(e) => setFormTargetValue(e.target.value)}
                          placeholder="100"
                          className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                        />
                      </div>
                    </div>
                  </>
                )}

                {formBindingKind === 'workout_metric' && (
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label htmlFor="gm-bind-metric" className="block text-[11px] text-[#98a4b5]">
                        Consistency Metric
                      </label>
                      <select
                        id="gm-bind-metric"
                        value={formMetric}
                        onChange={(e) => setFormMetric(e.target.value as GoalBindingMetric)}
                        className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs text-[#f3f5f7]"
                      >
                        <option value="workouts_7d">Workouts (7d)</option>
                        <option value="workouts_30d">Workouts (30d)</option>
                        <option value="current_streak_days">Streak (days)</option>
                        <option value="total_workouts">Total Workouts</option>
                      </select>
                    </div>
                    <div>
                      <label htmlFor="gm-bind-target" className="block text-[11px] text-[#98a4b5]">
                        Target
                      </label>
                      <input
                        id="gm-bind-target"
                        type="number"
                        min="1"
                        step="1"
                        value={formTargetValue}
                        onChange={(e) => setFormTargetValue(e.target.value)}
                        placeholder="4"
                        className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                      />
                    </div>
                  </div>
                )}

                {formBindingKind === 'brain_todo' && (
                  <div className="space-y-2">
                    <div>
                      <label htmlFor="gm-bind-todo" className="block text-[11px] text-[#98a4b5]">
                        Specific Todo
                      </label>
                      <select
                        id="gm-bind-todo"
                        value={formEntityId}
                        onChange={(e) => setFormEntityId(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                      >
                        <option value="">Or match by tag below…</option>
                        {brainTodos.map((t) => (
                          <option key={t.id} value={t.id}>
                            [{t.status === 'done' ? 'Done' : 'Open'}] {t.title}
                          </option>
                        ))}
                      </select>
                    </div>
                    {!formEntityId && (
                      <div>
                        <label htmlFor="gm-bind-tag" className="block text-[11px] text-[#98a4b5]">
                          Todo Tag Group (optional)
                        </label>
                        <input
                          id="gm-bind-tag"
                          type="text"
                          value={formTodoTag}
                          onChange={(e) => setFormTodoTag(e.target.value)}
                          placeholder="e.g. health"
                          className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                        />
                      </div>
                    )}
                  </div>
                )}

                {formBindingKind === 'brain_memory' && (
                  <div>
                    <label htmlFor="gm-bind-mem" className="block text-[11px] text-[#98a4b5]">
                      Vision Memory
                    </label>
                    <select
                      id="gm-bind-mem"
                      value={formEntityId}
                      onChange={(e) => setFormEntityId(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                    >
                      <option value="">Select a Second Brain memory…</option>
                      {brainMemories.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.pinned ? '★ ' : ''}
                          {m.title}
                        </option>
                      ))}
                    </select>
                  </div>
                )}
              </div>

              <button
                type="submit"
                disabled={saving || !formTitle.trim()}
                className="w-full rounded-xl bg-[#22c58b] py-2 text-xs font-semibold text-[#06130e] transition hover:bg-[#1eb37d] disabled:opacity-50"
              >
                {saving
                  ? 'Saving…'
                  : drawerMode === 'edit'
                    ? 'Save Node Changes'
                    : 'Create Goal Node'}
              </button>
            </form>
          ) : selectedNode ? (
            <div className="space-y-4">
              {/* Inspector Header */}
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="rounded-full bg-[#171d26] px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-[#98a4b5]">
                      {TIER_LABEL[selectedNode.tier]}
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${HEALTH_STYLE[selectedNode.health].bg} ${HEALTH_STYLE[selectedNode.health].text}`}
                    >
                      <span
                        className="h-1.5 w-1.5 rounded-full"
                        style={{ backgroundColor: HEALTH_STYLE[selectedNode.health].stroke }}
                      />
                      {HEALTH_STYLE[selectedNode.health].label}
                    </span>
                    <span className="inline-flex items-center gap-0.5 rounded-full bg-[#171d26] px-1.5 py-0.5 text-[10px] text-[#687588]">
                      {selectedNode.visibility === 'household' ? (
                        <>
                          <Users className="h-2.5 w-2.5" />
                          Shared
                        </>
                      ) : (
                        <>
                          <User className="h-2.5 w-2.5" />
                          Solo
                        </>
                      )}
                    </span>
                  </div>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => openEditForm(selectedNode)}
                      aria-label="Edit selected node"
                      className="rounded-lg p-1.5 text-[#687588] hover:bg-[#171d26] hover:text-[#f3f5f7]"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setConfirmDelete((v) => !v)
                        setCascadeDelete(selectedNode.childCount > 0)
                      }}
                      aria-label="Delete selected node"
                      className="rounded-lg p-1.5 text-[#687588] hover:bg-[#f06464]/15 hover:text-[#f06464]"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                <h3 className="mt-2 text-base font-semibold text-[#f3f5f7]">
                  {selectedNode.title}
                </h3>
                {selectedNode.description && (
                  <p className="mt-1 text-xs leading-relaxed text-[#98a4b5]">
                    {selectedNode.description}
                  </p>
                )}
                {selectedNode.dueDate && (
                  <p className="mt-1.5 text-[11px] tabular-nums text-[#687588]">
                    Target Date: <span className="text-[#98a4b5]">{selectedNode.dueDate}</span>
                  </p>
                )}
              </div>

              {/* Phase 3: Pillar Porter State Quick Switch */}
              {selectedNode.tier === 'pillar' && (
                <div
                  data-testid="pillar-state-controls"
                  className="rounded-xl border border-[#1f2733] bg-[#090b0e] p-3 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-[#98a4b5]">
                      Branch State (Porter)
                    </span>
                    <span className="rounded-full bg-[#171d26] px-2 py-0.5 text-[10px] font-semibold uppercase text-[#f3f5f7]">
                      {selectedNode.pillarState ?? 'active'}
                    </span>
                  </div>
                  <div className="mt-2 flex gap-1.5">
                    {(['active', 'maintenance', 'archived'] as GoalPillarState[]).map((st) => (
                      <button
                        key={st}
                        type="button"
                        disabled={(selectedNode.pillarState ?? 'active') === st}
                        onClick={() =>
                          void runPatchWithTradeOffGate(selectedNode.id, selectedNode.title, {
                            pillarState: st,
                          })
                        }
                        className={`flex-1 rounded-lg border py-1 text-[11px] font-medium capitalize transition ${
                          (selectedNode.pillarState ?? 'active') === st
                            ? 'border-[#22c58b]/50 bg-[#22c58b]/15 text-[#22c58b]'
                            : 'border-[#1f2733] bg-[#11151b] text-[#98a4b5] hover:border-[#2d3848] hover:text-[#f3f5f7]'
                        }`}
                      >
                        {st}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Phase 3: Unwired Lagging Milestone Amber Alert */}
              {selectedNode.tier === 'milestone' && unwiredLaggingIds.has(selectedNode.id) && (
                <div
                  data-testid="unwired-lagging-alert"
                  className="rounded-xl border border-[#e5a54b]/55 bg-[#e5a54b]/12 p-3 text-xs"
                >
                  <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-[#e5a54b]">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                    Unwired Lagging Goal (Amber)
                  </p>
                  <p className="mt-1 leading-relaxed text-[#f3f5f7]">
                    This lagging outcome has no connected controllable leading Leaf Node yet (e.g.
                    automated SIP, weekly workout adherence).
                  </p>
                  <button
                    type="button"
                    onClick={() => openCreateForm('leaf', selectedNode.id)}
                    className="mt-2 inline-flex items-center gap-1 rounded-lg bg-[#e5a54b] px-2.5 py-1 text-[11px] font-semibold text-[#06130e] hover:opacity-90"
                  >
                    <Plus className="h-3 w-3" />
                    Add Leading Leaf
                  </button>
                </div>
              )}

              {/* Triggered Recovery Rule Alert when Milestone slips to Amber/Red */}
              {selectedNode.tier === 'milestone' &&
                (selectedNode.health === 'amber' || selectedNode.health === 'red') &&
                (selectedNode.recoveryRule?.trim() || selectedNode.likelyFailurePoint?.trim()) && (
                  <div
                    data-testid="premortem-recovery-alert"
                    className={`rounded-xl border p-3 text-xs ${
                      selectedNode.health === 'red'
                        ? 'border-[#f06464]/55 bg-[#f06464]/12'
                        : 'border-[#e5a54b]/55 bg-[#e5a54b]/12'
                    }`}
                  >
                    <p
                      className={`flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider ${
                        selectedNode.health === 'red' ? 'text-[#f06464]' : 'text-[#e5a54b]'
                      }`}
                    >
                      <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
                      Recovery Rule Triggered ({HEALTH_STYLE[selectedNode.health].label})
                    </p>
                    {selectedNode.recoveryRule?.trim() && (
                      <p className="mt-1.5 font-medium leading-relaxed text-[#f3f5f7]">
                        {selectedNode.recoveryRule}
                      </p>
                    )}
                    {selectedNode.likelyFailurePoint?.trim() && (
                      <p className="mt-1 text-[11px] text-[#98a4b5]">
                        Likely failure point: {selectedNode.likelyFailurePoint}
                      </p>
                    )}
                  </div>
                )}

              {/* Embedded Foveal Focus Execution Panel for Leaf Nodes */}
              {selectedNode.tier === 'leaf' && (
                <FocusExecutionPanel
                  node={selectedNode}
                  parentMilestone={activeFocusParentMilestone}
                  onExitFocus={isFovealFocusActive ? () => handleToggleFocusLens(false) : undefined}
                />
              )}

              {/* Milestone Pre-Mortem Card + Quick Inline Editor */}
              {selectedNode.tier === 'milestone' && (
                <div
                  data-testid="milestone-premortem-card"
                  className="rounded-xl border border-[#1f2733] bg-[#090b0e] p-3 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-[#e5a54b]">
                      <ShieldAlert className="h-3 w-3" />
                      Pre-Mortem Protocol
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        setInlineFailurePoint(selectedNode.likelyFailurePoint ?? '')
                        setInlineRecoveryRule(selectedNode.recoveryRule ?? '')
                        setEditingPremortem((v) => !v)
                      }}
                      className="text-[11px] font-medium text-[#38bdf8] hover:underline"
                    >
                      {editingPremortem ? 'Cancel' : 'Edit Pre-Mortem'}
                    </button>
                  </div>

                  {editingPremortem ? (
                    <div className="mt-2.5 space-y-2">
                      <div>
                        <label
                          htmlFor="inline-failure-point"
                          className="block text-[10px] text-[#98a4b5]"
                        >
                          Most likely point of failure
                        </label>
                        <textarea
                          id="inline-failure-point"
                          rows={2}
                          value={inlineFailurePoint}
                          onChange={(e) => setInlineFailurePoint(e.target.value)}
                          className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                        />
                      </div>
                      <div>
                        <label
                          htmlFor="inline-recovery-rule"
                          className="block text-[10px] text-[#98a4b5]"
                        >
                          Immediate recovery rule
                        </label>
                        <textarea
                          id="inline-recovery-rule"
                          rows={2}
                          value={inlineRecoveryRule}
                          onChange={(e) => setInlineRecoveryRule(e.target.value)}
                          className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7]"
                        />
                      </div>
                      <button
                        type="button"
                        onClick={async () => {
                          await updateMilestonePremortem(
                            selectedNode.id,
                            inlineFailurePoint,
                            inlineRecoveryRule,
                          )
                          setEditingPremortem(false)
                        }}
                        className="w-full rounded-lg bg-[#e5a54b] py-1.5 text-xs font-semibold text-[#06130e] hover:opacity-90"
                      >
                        Save Pre-Mortem
                      </button>
                    </div>
                  ) : selectedNode.likelyFailurePoint?.trim() ||
                    selectedNode.recoveryRule?.trim() ? (
                    <div className="mt-2 space-y-1.5">
                      {selectedNode.likelyFailurePoint?.trim() && (
                        <div>
                          <p className="text-[10px] uppercase tracking-wider text-[#687588]">
                            Likely Failure Point
                          </p>
                          <p className="mt-0.5 text-[#98a4b5]">{selectedNode.likelyFailurePoint}</p>
                        </div>
                      )}
                      {selectedNode.recoveryRule?.trim() && (
                        <div>
                          <p className="text-[10px] uppercase tracking-wider text-[#687588]">
                            Immediate Recovery Rule
                          </p>
                          <p className="mt-0.5 text-[#f3f5f7]">{selectedNode.recoveryRule}</p>
                        </div>
                      )}
                    </div>
                  ) : (
                    <p className="mt-1.5 text-[11px] text-[#687588]">
                      No pre-mortem defined yet. Foreshadowing failure doubles goal attainment when
                      metrics slip.
                    </p>
                  )}
                </div>
              )}

              {/* Live Telemetry Card */}
              <div className="rounded-xl border border-[#1f2733] bg-[#090b0e] p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-[#38bdf8]">
                    <Activity className="h-3 w-3" />
                    Live Telemetry
                  </span>
                  <span className="text-[10px] capitalize text-[#687588]">
                    {selectedNode.binding
                      ? BINDING_KIND_LABELS[selectedNode.binding.kind]
                      : selectedNode.telemetry.source === 'rollup'
                        ? 'Child Rollup'
                        : 'Manual'}
                  </span>
                </div>

                {selectedNode.telemetry.warning && (
                  <div className="mt-2 flex items-start gap-1.5 rounded-lg border border-[#f06464]/35 bg-[#f06464]/10 p-2 text-[11px] text-[#f06464]">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    <span>{selectedNode.telemetry.warning}</span>
                  </div>
                )}

                {selectedNode.telemetry.entityLabel && (
                  <p className="mt-2 text-xs font-medium text-[#f3f5f7]">
                    {selectedNode.telemetry.entityLabel}
                  </p>
                )}

                {selectedNode.telemetry.displayValue && (
                  <p className="mt-1 text-sm font-semibold tabular-nums text-[#22c58b]">
                    {selectedNode.telemetry.displayValue}
                  </p>
                )}

                {selectedNode.telemetry.progressPct !== null && (
                  <div className="mt-2.5">
                    <div className="h-2 w-full overflow-hidden rounded-full bg-[#171d26]">
                      <div
                        className="h-full rounded-full transition-all"
                        style={{
                          width: `${Math.min(100, Math.max(0, selectedNode.telemetry.progressPct))}%`,
                          backgroundColor: HEALTH_STYLE[selectedNode.health].stroke,
                        }}
                      />
                    </div>
                    <p className="mt-1 text-right text-[10px] tabular-nums text-[#687588]">
                      {selectedNode.telemetry.progressPct.toFixed(1)}%
                    </p>
                  </div>
                )}

                {selectedNode.telemetry.visionExcerpt && (
                  <blockquote className="mt-2 border-l-2 border-[#38bdf8]/50 pl-2.5 text-xs italic text-[#98a4b5]">
                    {selectedNode.telemetry.visionExcerpt}
                  </blockquote>
                )}
              </div>

              {/* Quick Inspector Actions */}
              <div className="flex flex-wrap gap-2">
                {NEXT_TIER[selectedNode.tier] && (
                  <button
                    type="button"
                    onClick={() => openCreateForm(NEXT_TIER[selectedNode.tier]!, selectedNode.id)}
                    className="inline-flex flex-1 items-center justify-center gap-1 rounded-xl bg-[#22c58b] px-3 py-2 text-xs font-semibold text-[#06130e] hover:bg-[#1eb37d]"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    Add {TIER_LABEL[NEXT_TIER[selectedNode.tier]!]}
                  </button>
                )}

                {(selectedNode.tier === 'leaf' || !selectedNode.binding) && (
                  <button
                    type="button"
                    onClick={() =>
                      void patchGoalNode(selectedNode.id, {
                        status: selectedNode.status === 'completed' ? 'active' : 'completed',
                      })
                    }
                    className="inline-flex flex-1 items-center justify-center gap-1 rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-xs font-medium text-[#f3f5f7] hover:border-[#22c58b]"
                  >
                    <Check className="h-3.5 w-3.5 text-[#22c58b]" />
                    {selectedNode.status === 'completed' ? 'Reopen' : 'Mark Complete'}
                  </button>
                )}
              </div>

              {/* Delete Confirmation Box */}
              {confirmDelete && (
                <div className="space-y-2 rounded-xl border border-[#f06464]/40 bg-[#f06464]/10 p-3 text-xs">
                  <p className="font-medium text-[#f3f5f7]">
                    Delete &ldquo;{selectedNode.title}&rdquo;?
                  </p>
                  {selectedNode.childCount > 0 && (
                    <label className="flex items-center gap-2 text-[11px] text-[#f3f5f7]">
                      <input
                        type="checkbox"
                        checked={cascadeDelete}
                        onChange={(e) => setCascadeDelete(e.target.checked)}
                        className="h-3.5 w-3.5 accent-[#f06464]"
                      />
                      Also delete {selectedNode.childCount} child branch
                      {selectedNode.childCount === 1 ? '' : 'es'} (cascade)
                    </label>
                  )}
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={selectedNode.childCount > 0 && !cascadeDelete}
                      onClick={() => void handleDeleteNode()}
                      className="rounded-lg bg-[#f06464] px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-40"
                    >
                      Confirm Delete
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmDelete(false)}
                      className="rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-1.5 text-xs text-[#98a4b5]"
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="py-10 text-center text-xs text-[#687588]">
              Select any node on the mind map to inspect live telemetry, edit bindings, or add child
              branches.
            </div>
          )}
        </aside>
      </div>

      {/* Phase 3 Modals & Drawers */}
      <TradeOffGateModal
        open={Boolean(tradeOffPending)}
        pendingTitle={tradeOffPending?.pendingTitle ?? ''}
        gate={tradeOffPending?.gate ?? null}
        submitting={tradeOffSubmitting}
        onCancel={() => setTradeOffPending(null)}
        onConfirmSwap={async (demotePillarId) => {
          if (!tradeOffPending) return
          setTradeOffSubmitting(true)
          try {
            await tradeOffPending.retry({ demotePillarId })
            setTradeOffPending(null)
          } finally {
            setTradeOffSubmitting(false)
          }
        }}
        onConfirmOverride={async (rationale) => {
          if (!tradeOffPending) return
          setTradeOffSubmitting(true)
          try {
            await tradeOffPending.retry({ overrideRationale: rationale })
            setTradeOffPending(null)
          } finally {
            setTradeOffSubmitting(false)
          }
        }}
      />

      <OrphanWorkDrawer
        open={orphanDrawerOpen}
        orphans={alignmentAudit.orphanWork.orphanTodos}
        openTodosCount={alignmentAudit.orphanWork.openTodosCount}
        orphanRatioPct={alignmentAudit.orphanWork.orphanRatioPct}
        latestSweep={alignmentAudit.orphanWork.latestWeeklySweep}
        linkableNodes={goalMap.nodes}
        onClose={() => setOrphanDrawerOpen(false)}
        onResolve={resolveOrphanTodo}
        onRunSweep={runOrphanSweep}
      />

      <ExecutiveReviewModal
        open={reviewModalOpen}
        reviews={executiveReviews}
        onClose={() => setReviewModalOpen(false)}
        onGenerate={generateExecutiveReview}
      />
    </div>
  )
}
