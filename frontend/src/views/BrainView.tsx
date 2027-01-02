import { useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  Archive,
  Brain,
  Check,
  CheckCircle2,
  Circle,
  Compass,
  Copy,
  Download,
  Dumbbell,
  Flame,
  Layers,
  Lock,
  MessageSquare,
  Paperclip,
  Pencil,
  Pin,
  Plus,
  RefreshCw,
  Repeat,
  Search,
  Sparkles,
  StickyNote,
  Tag,
  Trash2,
  TrendingUp,
  Trophy,
  Users,
  User,
  X,
} from 'lucide-react'
import { GoalMindMapPanel } from '../components/GoalMindMapPanel'
import { TrackersPanel } from '../components/TrackersPanel'
import { VaultPanel } from '../components/VaultPanel'
import {
  type BrainExercise,
  type BrainItem,
  type BrainItemType,
  type BrainVisibility,
} from '../data/mockData'
import { apiFetch } from '../lib/api'
import { useArca } from '../state/arcaStore'

const WORKOUT_TYPES = ['strength', 'run', 'cardio', 'mobility', 'sport', 'other'] as const

function parseCommaList(raw: string): string[] {
  return raw
    .split(',')
    .map((s) => s.trim().toLowerCase())
    .filter(Boolean)
}

function getExercises(item: BrainItem): BrainExercise[] {
  const raw = item.metadata?.exercises
  if (!Array.isArray(raw)) return []
  return raw.filter((e): e is BrainExercise => Boolean(e && typeof e === 'object' && 'name' in e))
}

interface BrainAttachment {
  id?: string
  s3_key?: string
  mime_type?: string
  filename?: string
  size_bytes?: number
  caption?: string
  url?: string
}

function getAttachments(item: BrainItem): BrainAttachment[] {
  const raw = item.metadata?.attachments
  if (!Array.isArray(raw)) return []
  return raw.filter((a): a is BrainAttachment => Boolean(a && typeof a === 'object'))
}

function formatBytes(bytes?: number): string {
  if (!bytes || bytes <= 0) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function formatExerciseLine(ex: BrainExercise): string {
  const parts: string[] = []
  if (ex.sets && ex.reps) parts.push(`${ex.sets}×${ex.reps}`)
  else if (ex.reps) parts.push(`${ex.reps} reps`)
  if (typeof ex.weight_kg === 'number' && ex.weight_kg > 0) parts.push(`@ ${ex.weight_kg} kg`)
  if (typeof ex.distance_km === 'number' && ex.distance_km > 0) parts.push(`${ex.distance_km} km`)
  if (typeof ex.duration_sec === 'number' && ex.duration_sec > 0) {
    const mins = Math.round(ex.duration_sec / 60)
    parts.push(mins >= 1 ? `${mins}m` : `${ex.duration_sec}s`)
  }
  return parts.join(' ')
}

function getTickers(item: BrainItem): string[] {
  const raw = item.metadata?.tickers
  if (!Array.isArray(raw)) return []
  return raw.map((t) => String(t).toUpperCase()).filter(Boolean)
}

function getKnowledgeLayer(item: BrainItem): string {
  const layer = String(item.metadata?.knowledge_layer || '').toLowerCase()
  if (layer) return layer
  if (item.source === 'whatsapp' && item.status !== 'archived') return 'raw'
  return ''
}

function getSourceRefsCount(item: BrainItem): number {
  const refs = item.metadata?.source_refs
  return Array.isArray(refs) ? refs.length : 0
}

function matchesSearch(item: BrainItem, q: string): boolean {
  const needle = q.trim().toLowerCase()
  if (!needle) return true
  const tokens = needle.split(/\s+/).filter(Boolean)
  const exNames = getExercises(item)
    .map((e) => `${e.name} ${e.notes || ''}`)
    .join(' ')
  const tickerText = getTickers(item).join(' ')
  const haystack = [
    item.title,
    item.content,
    item.tags.join(' '),
    item.searchKeywords.join(' '),
    exNames,
    tickerText,
    String(item.metadata?.workout_type || ''),
    item.type,
  ]
    .join(' ')
    .toLowerCase()
  return tokens.every((tok) => haystack.includes(tok))
}

export function BrainView() {
  const {
    mode,
    scope,
    brainSubTab: subTab,
    setBrainSubTab: setSubTab,
    brainItems,
    brainWorkoutStats,
    brainLoading,
    loadBrain,
    upsertBrainItem,
    patchBrainItem,
    deleteBrainItem,
  } = useArca()

  const [query, setQuery] = useState('')
  const [activeTag, setActiveTag] = useState<string | null>(null)
  const [showCompleted, setShowCompleted] = useState(false)
  const [showRawRefs, setShowRawRefs] = useState(false)
  const [rawRefs, setRawRefs] = useState<BrainItem[]>([])
  const [rawRefsLoading, setRawRefsLoading] = useState(false)
  const [copiedPrompt, setCopiedPrompt] = useState(false)
  const [lightboxImg, setLightboxImg] = useState<{
    url: string
    title: string
    filename: string
  } | null>(null)

  // Modal state for create / edit
  const [modalOpen, setModalOpen] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [formType, setFormType] = useState<BrainItemType>('memory')
  const [formTitle, setFormTitle] = useState('')
  const [formContent, setFormContent] = useState('')
  const [formDate, setFormDate] = useState('')
  const [formPinned, setFormPinned] = useState(false)
  const [formTags, setFormTags] = useState('')
  const [formKeywords, setFormKeywords] = useState('')
  const [formVisibility, setFormVisibility] = useState<BrainVisibility>('solo')
  const [formPriority, setFormPriority] = useState<'low' | 'medium' | 'high'>('medium')
  const [formRecurrence, setFormRecurrence] = useState<'' | 'daily' | 'weekly' | 'monthly'>('')
  const [formWorkoutType, setFormWorkoutType] = useState<string>('strength')
  const [formDuration, setFormDuration] = useState('')
  const [formRpe, setFormRpe] = useState('')
  const [formExercises, setFormExercises] = useState<
    Array<{ name: string; sets: string; reps: string; weight_kg: string; distance_km: string }>
  >([])

  const todayIso = new Date().toISOString().slice(0, 10)

  const activeItems = useMemo(
    () => brainItems.filter((i) => i.status !== 'archived'),
    [brainItems],
  )

  const pendingRawCount = useMemo(
    () => activeItems.filter((i) => getKnowledgeLayer(i) === 'raw').length,
    [activeItems],
  )

  const toggleRawRefs = () => {
    setShowRawRefs((prev) => !prev)
  }

  useEffect(() => {
    setRawRefs([])
    if (!showRawRefs || mode !== 'live') {
      setRawRefsLoading(false)
      return
    }
    let active = true
    setRawRefsLoading(true)
    apiFetch<{ items: Array<Record<string, unknown>> }>(
      `/api/v1/brain/items?include_archived=true&status=archived&scope=${encodeURIComponent(scope)}&limit=100`,
    )
      .then((res) => {
        if (!active) return
        const mapped: BrainItem[] = (res.items || [])
          .filter((r) => {
            const meta = (r.metadata as Record<string, unknown>) || {}
            return meta.knowledge_layer === 'raw_ref' || r.source === 'whatsapp'
          })
          .map((r) => ({
            id: String(r.id || ''),
            type: (r.type as BrainItemType) || 'memory',
            title: String(r.title || ''),
            content: String(r.content || ''),
            status: 'archived',
            date: (r.date as string | null) ?? null,
            pinned: Boolean(r.pinned),
            tags: Array.isArray(r.tags) ? r.tags.map(String) : [],
            searchKeywords: Array.isArray(r.search_keywords) ? r.search_keywords.map(String) : [],
            visibility: r.visibility === 'household' ? 'household' : 'solo',
            source: (r.source as BrainItem['source']) || 'whatsapp',
            metadata: (r.metadata as Record<string, unknown>) || {},
          }))
        setRawRefs(mapped)
      })
      .catch(() => {
        if (active) setRawRefs([])
      })
      .finally(() => {
        if (active) setRawRefsLoading(false)
      })
    return () => {
      active = false
    }
  }, [showRawRefs, mode, scope])

  const counts = useMemo(() => {
    let openTodos = 0
    let overdueTodos = 0
    let workouts = 0
    let memories = 0
    let pinned = 0
    for (const i of activeItems) {
      if (i.pinned) pinned += 1
      if (i.type === 'todo') {
        if (i.status === 'open') {
          openTodos += 1
          if (i.date && i.date < todayIso) overdueTodos += 1
        }
      } else if (i.type === 'workout') {
        workouts += 1
      } else {
        memories += 1
      }
    }
    return { openTodos, overdueTodos, workouts, memories, pinned }
  }, [activeItems, todayIso])

  const topTags = useMemo(() => {
    const map = new Map<string, number>()
    for (const i of activeItems) {
      for (const t of i.tags) {
        map.set(t, (map.get(t) ?? 0) + 1)
      }
    }
    return [...map.entries()]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, 12)
      .map(([tag]) => tag)
  }, [activeItems])

  const pinnedItems = useMemo(
    () => activeItems.filter((i) => i.pinned),
    [activeItems],
  )

  const filteredItems = useMemo(() => {
    return activeItems
      .filter((item) => {
        if (subTab === 'todo' && item.type !== 'todo') return false
        if (subTab === 'workout' && item.type !== 'workout') return false
        if (subTab === 'memory' && item.type !== 'memory' && item.type !== 'note') return false
        if (activeTag && !item.tags.includes(activeTag)) return false
        if (!matchesSearch(item, query)) return false
        return true
      })
      .sort((a, b) => {
        if (subTab === 'todo') {
          if (a.status !== b.status) return a.status === 'open' ? -1 : 1
          return (a.date || '9999-12-31').localeCompare(b.date || '9999-12-31')
        }
        const aKey = `${a.pinned ? '1' : '0'}_${a.date || ''}_${a.updatedAt || ''}`
        const bKey = `${b.pinned ? '1' : '0'}_${b.date || ''}_${b.updatedAt || ''}`
        return bKey.localeCompare(aKey)
      })
  }, [activeItems, subTab, activeTag, query])

  const openFilteredTodos = useMemo(
    () => filteredItems.filter((i) => i.type === 'todo' && i.status === 'open'),
    [filteredItems],
  )
  const doneFilteredTodos = useMemo(
    () => filteredItems.filter((i) => i.type === 'todo' && i.status === 'done'),
    [filteredItems],
  )

  const openCreateModal = (defaultType: BrainItemType) => {
    setEditingId(null)
    setFormType(defaultType)
    setFormTitle('')
    setFormContent('')
    setFormDate(defaultType === 'workout' ? todayIso : '')
    setFormPinned(false)
    setFormTags('')
    setFormKeywords('')
    setFormVisibility('solo')
    setFormPriority('medium')
    setFormRecurrence('')
    setFormWorkoutType('strength')
    setFormDuration('')
    setFormRpe('')
    setFormExercises(
      defaultType === 'workout'
        ? [{ name: '', sets: '3', reps: '8', weight_kg: '', distance_km: '' }]
        : [],
    )
    setModalOpen(true)
  }

  const openEditModal = (item: BrainItem) => {
    setEditingId(item.id)
    setFormType(item.type)
    setFormTitle(item.title)
    setFormContent(item.content)
    setFormDate(item.date || '')
    setFormPinned(item.pinned)
    setFormTags(item.tags.join(', '))
    setFormKeywords(item.searchKeywords.join(', '))
    setFormVisibility(item.visibility)
    const prio = String(item.metadata?.priority || 'medium')
    setFormPriority(prio === 'high' || prio === 'low' ? prio : 'medium')
    const rec = String(item.metadata?.recurrence || '')
    setFormRecurrence(
      rec === 'daily' || rec === 'weekly' || rec === 'monthly' ? rec : '',
    )
    setFormWorkoutType(String(item.metadata?.workout_type || 'strength'))
    setFormDuration(
      item.metadata?.duration_min != null ? String(item.metadata.duration_min) : '',
    )
    setFormRpe(item.metadata?.rpe != null ? String(item.metadata.rpe) : '')
    setFormExercises(
      getExercises(item).map((ex) => ({
        name: ex.name || '',
        sets: ex.sets != null ? String(ex.sets) : '',
        reps: ex.reps != null ? String(ex.reps) : '',
        weight_kg: ex.weight_kg != null ? String(ex.weight_kg) : '',
        distance_km: ex.distance_km != null ? String(ex.distance_km) : '',
      })),
    )
    setModalOpen(true)
  }

  const handleSave = async (e: FormEvent) => {
    e.preventDefault()
    if (!formTitle.trim()) return

    const metadata: Record<string, unknown> = {}
    if (formType === 'todo') {
      metadata.priority = formPriority
      if (formRecurrence) metadata.recurrence = formRecurrence
    } else if (formType === 'workout') {
      metadata.workout_type = formWorkoutType
      if (formDuration.trim()) metadata.duration_min = Number(formDuration)
      if (formRpe.trim()) metadata.rpe = Number(formRpe)
      const cleanedEx = formExercises
        .filter((row) => row.name.trim())
        .map((row) => ({
          name: row.name.trim(),
          sets: row.sets ? Number(row.sets) : undefined,
          reps: row.reps ? Number(row.reps) : undefined,
          weight_kg: row.weight_kg ? Number(row.weight_kg) : undefined,
          distance_km: row.distance_km ? Number(row.distance_km) : undefined,
        }))
      if (cleanedEx.length > 0) metadata.exercises = cleanedEx
    }

    await upsertBrainItem({
      id: editingId ?? undefined,
      type: formType,
      title: formTitle.trim(),
      content: formContent.trim(),
      date: formDate.trim() || null,
      pinned: formPinned,
      tags: parseCommaList(formTags),
      searchKeywords: parseCommaList(formKeywords),
      visibility: formVisibility,
      metadata,
    })
    setModalOpen(false)
  }

  const renderCard = (item: BrainItem) => {
    const isTodo = item.type === 'todo'
    const isDone = item.status === 'done'
    const isWorkout = item.type === 'workout'
    const prio = String(item.metadata?.priority || 'medium')
    const exercises = isWorkout ? getExercises(item) : []
    const attachments = getAttachments(item)
    const isOverdue = isTodo && !isDone && Boolean(item.date && item.date < todayIso)
    const isDueToday = isTodo && !isDone && Boolean(item.date && item.date === todayIso)

    return (
      <article
        key={item.id}
        className={`rounded-xl border p-3.5 transition ${
          isDone
            ? 'border-[#1f2733]/70 bg-[#0d1015]/70 opacity-75'
            : 'border-[#1f2733] bg-[#11151b] hover:border-[#2d3848]'
        }`}
      >
        <div className="flex items-start gap-3">
          {isTodo ? (
            <button
              type="button"
              onClick={() =>
                void patchBrainItem(item.id, { status: isDone ? 'open' : 'done' })
              }
              aria-label={isDone ? `Reopen ${item.title}` : `Complete ${item.title}`}
              className="mt-0.5 shrink-0 text-[#687588] transition hover:text-[#22c58b]"
            >
              {isDone ? (
                <CheckCircle2 className="h-5 w-5 text-[#22c58b]" />
              ) : (
                <Circle className="h-5 w-5" />
              )}
            </button>
          ) : (
            <div
              className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg ${
                isWorkout
                  ? 'bg-[#e5a54b]/15 text-[#e5a54b]'
                  : item.pinned
                    ? 'bg-[#38bdf8]/15 text-[#38bdf8]'
                    : 'bg-[#22c58b]/12 text-[#22c58b]'
              }`}
            >
              {isWorkout ? (
                <Dumbbell className="h-3.5 w-3.5" />
              ) : item.type === 'memory' ? (
                <Brain className="h-3.5 w-3.5" />
              ) : (
                <StickyNote className="h-3.5 w-3.5" />
              )}
            </div>
          )}

          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <h3
                className={`text-sm font-semibold ${
                  isDone ? 'text-[#98a4b5] line-through' : 'text-[#f3f5f7]'
                }`}
              >
                {item.title}
              </h3>

              {isTodo && prio === 'high' && !isDone && (
                <span className="rounded-full bg-[#f06464]/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-[#f06464]">
                  High
                </span>
              )}

              {isTodo && Boolean(item.metadata?.recurrence) && (
                <span className="inline-flex items-center gap-0.5 rounded-full bg-[#38bdf8]/12 px-2 py-0.5 text-[10px] font-medium capitalize text-[#38bdf8]">
                  <Repeat className="h-2.5 w-2.5" />
                  {String(item.metadata.recurrence)}
                </span>
              )}

              {isWorkout && Boolean(item.metadata?.workout_type) && (
                <span className="rounded-full bg-[#e5a54b]/15 px-2 py-0.5 text-[10px] font-semibold capitalize text-[#e5a54b]">
                  {String(item.metadata.workout_type)}
                </span>
              )}

              {isWorkout && item.metadata?.duration_min != null && (
                <span className="rounded-full bg-[#171d26] px-2 py-0.5 text-[10px] font-medium tabular-nums text-[#98a4b5]">
                  {String(item.metadata.duration_min)}m
                </span>
              )}

              {isWorkout && item.metadata?.rpe != null && (
                <span className="rounded-full bg-[#171d26] px-2 py-0.5 text-[10px] font-medium tabular-nums text-[#98a4b5]">
                  RPE {String(item.metadata.rpe)}
                </span>
              )}

              {item.source === 'gemini' && (
                <span className="inline-flex items-center gap-0.5 rounded-full bg-[#38bdf8]/12 px-1.5 py-0.5 text-[10px] font-medium text-[#38bdf8]">
                  <Sparkles className="h-2.5 w-2.5" />
                  Gemini
                </span>
              )}

              {item.source === 'whatsapp' && (
                <span className="inline-flex items-center gap-0.5 rounded-full bg-[#22c58b]/15 px-1.5 py-0.5 text-[10px] font-medium text-[#22c58b]">
                  <MessageSquare className="h-2.5 w-2.5" />
                  WhatsApp
                </span>
              )}

              {getKnowledgeLayer(item) === 'raw' && (
                <span className="rounded-full bg-[#e5a54b]/15 px-1.5 py-0.5 text-[10px] font-semibold text-[#e5a54b]">
                  Raw Inbox
                </span>
              )}

              {getKnowledgeLayer(item) === 'distilled' && (
                <span className="inline-flex items-center gap-0.5 rounded-full bg-[#a855f7]/15 px-1.5 py-0.5 text-[10px] font-semibold text-[#c084fc]">
                  <Layers className="h-2.5 w-2.5" />
                  Distilled
                  {getSourceRefsCount(item) > 0 ? ` · ${getSourceRefsCount(item)} refs` : ''}
                </span>
              )}

              {typeof item.metadata?.sentiment === 'string' &&
                ['bullish', 'bearish', 'cautious', 'neutral'].includes(
                  item.metadata.sentiment.toLowerCase(),
                ) && (
                  <span
                    className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold capitalize ${
                      item.metadata.sentiment === 'bullish'
                        ? 'bg-[#22c58b]/15 text-[#22c58b]'
                        : item.metadata.sentiment === 'bearish'
                          ? 'bg-[#f06464]/15 text-[#f06464]'
                          : 'bg-[#e5a54b]/15 text-[#e5a54b]'
                    }`}
                  >
                    {item.metadata.sentiment}
                  </span>
                )}

              <span className="inline-flex items-center gap-0.5 rounded-full bg-[#171d26] px-1.5 py-0.5 text-[10px] text-[#687588]">
                {item.visibility === 'household' ? (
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

            {item.content && (
              <p className="mt-1 whitespace-pre-wrap text-xs leading-relaxed text-[#98a4b5]">
                {item.content}
              </p>
            )}

            {attachments.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-2">
                {attachments.map((att, idx) => {
                  const isImg = Boolean(att.mime_type?.startsWith('image/'))
                  const fname = att.filename || 'attachment'
                  if (isImg && att.url) {
                    return (
                      <button
                        key={att.id || `${item.id}_att_${idx}`}
                        type="button"
                        onClick={() =>
                          setLightboxImg({
                            url: att.url!,
                            title: item.title,
                            filename: fname,
                          })
                        }
                        className="group relative overflow-hidden rounded-lg border border-[#1f2733] bg-[#090b0e] transition hover:border-[#22c58b]"
                      >
                        <img
                          src={att.url}
                          alt={att.caption || item.title}
                          loading="lazy"
                          className="h-24 w-24 object-cover transition group-hover:scale-105 sm:h-28 sm:w-28"
                        />
                      </button>
                    )
                  }
                  return (
                    <a
                      key={att.id || `${item.id}_att_${idx}`}
                      href={att.url || '#'}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1.5 rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs text-[#98a4b5] transition hover:border-[#2d3848] hover:text-[#f3f5f7]"
                    >
                      <Paperclip className="h-3.5 w-3.5 text-[#22c58b]" />
                      <span className="max-w-[160px] truncate">{fname}</span>
                      {att.size_bytes ? (
                        <span className="text-[10px] text-[#687588]">
                          ({formatBytes(att.size_bytes)})
                        </span>
                      ) : null}
                    </a>
                  )
                })}
              </div>
            )}

            {exercises.length > 0 && (
              <div className="mt-2 grid grid-cols-1 gap-1 sm:grid-cols-2">
                {exercises.map((ex, idx) => (
                  <div
                    key={`${item.id}_ex_${idx}`}
                    className="flex items-center justify-between rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs"
                  >
                    <span className="truncate font-medium text-[#f3f5f7]">{ex.name}</span>
                    <span className="ml-2 shrink-0 tabular-nums text-[#22c58b]">
                      {formatExerciseLine(ex)}
                    </span>
                  </div>
                ))}
              </div>
            )}

            <div className="mt-2 flex flex-wrap items-center gap-1.5">
              {item.date && (
                <span
                  className={`rounded-md px-1.5 py-0.5 text-[10px] font-medium tabular-nums ${
                    isOverdue
                      ? 'bg-[#f06464]/15 text-[#f06464]'
                      : isDueToday
                        ? 'bg-[#22c58b]/15 text-[#22c58b]'
                        : 'bg-[#090b0e] text-[#687588]'
                  }`}
                >
                  {isOverdue ? `Overdue · ${item.date}` : isDueToday ? 'Due Today' : item.date}
                </span>
              )}
              {item.tags.map((tag) => (
                <button
                  key={tag}
                  type="button"
                  onClick={() => setActiveTag((prev) => (prev === tag ? null : tag))}
                  className={`rounded-full px-2 py-0.5 text-[10px] font-medium transition ${
                    activeTag === tag
                      ? 'bg-[#22c58b]/20 text-[#22c58b]'
                      : 'bg-[#171d26] text-[#98a4b5] hover:text-[#f3f5f7]'
                  }`}
                >
                  #{tag}
                </button>
              ))}
              {getTickers(item).map((sym) => (
                <button
                  key={sym}
                  type="button"
                  onClick={() => setQuery(sym)}
                  className="rounded-full bg-[#38bdf8]/12 px-2 py-0.5 font-mono text-[10px] font-semibold text-[#38bdf8] transition hover:bg-[#38bdf8]/25"
                >
                  ${sym}
                </button>
              ))}
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1">
            {!isTodo && (
              <button
                type="button"
                onClick={() => void patchBrainItem(item.id, { pinned: !item.pinned })}
                aria-label={item.pinned ? `Unpin ${item.title}` : `Pin ${item.title}`}
                title={item.pinned ? 'Unpin from Gemini context' : 'Pin for Gemini context'}
                className={`rounded-lg p-1.5 transition ${
                  item.pinned
                    ? 'bg-[#38bdf8]/15 text-[#38bdf8]'
                    : 'text-[#687588] hover:bg-[#171d26] hover:text-[#f3f5f7]'
                }`}
              >
                <Pin className="h-3.5 w-3.5" />
              </button>
            )}
            <button
              type="button"
              onClick={() => openEditModal(item)}
              aria-label={`Edit ${item.title}`}
              className="rounded-lg p-1.5 text-[#687588] transition hover:bg-[#171d26] hover:text-[#f3f5f7]"
            >
              <Pencil className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => void deleteBrainItem(item.id)}
              aria-label={`Delete ${item.title}`}
              className="rounded-lg p-1.5 text-[#687588] transition hover:bg-[#f06464]/15 hover:text-[#f06464]"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </article>
    )
  }

  return (
    <div className="space-y-4">
      {/* Header + Quick Action */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-[#f3f5f7]">Second Brain</h1>
          <p className="text-xs text-[#687588]">
            Memories, todos &amp; workouts synced live with Gemini MCP
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadBrain()}
            disabled={brainLoading}
            aria-label="Refresh Second Brain"
            className="flex h-8 w-8 items-center justify-center rounded-lg border border-[#1f2733] bg-[#11151b] text-[#98a4b5] transition hover:border-[#2d3848] hover:text-[#f3f5f7]"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${brainLoading ? 'animate-spin text-[#22c58b]' : ''}`} />
          </button>
          <button
            type="button"
            onClick={() =>
              openCreateModal(
                subTab === 'todo' ? 'todo' : subTab === 'workout' ? 'workout' : 'memory',
              )
            }
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#22c58b] px-3 py-1.5 text-xs font-semibold text-[#06130e] transition hover:bg-[#1eb37d]"
          >
            <Plus className="h-3.5 w-3.5" />
            New Entry
          </button>
        </div>
      </div>

      {/* Compact Stats Row */}
      <div className="grid grid-cols-3 gap-2.5">
        <button
          type="button"
          onClick={() => setSubTab('todo')}
          className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3 text-left transition hover:border-[#2d3848]"
        >
          <p className="text-[11px] font-medium text-[#687588]">Open Todos</p>
          <div className="mt-1 flex items-baseline gap-1.5">
            <span className="text-lg font-semibold tabular-nums text-[#f3f5f7]">
              {counts.openTodos}
            </span>
            {counts.overdueTodos > 0 && (
              <span className="text-[10px] font-medium text-[#f06464]">
                {counts.overdueTodos} overdue
              </span>
            )}
          </div>
        </button>

        <button
          type="button"
          onClick={() => setSubTab('workout')}
          className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3 text-left transition hover:border-[#2d3848]"
        >
          <p className="flex items-center gap-1 text-[11px] font-medium text-[#687588]">
            <Flame className="h-3 w-3 text-[#e5a54b]" />
            Streak
          </p>
          <div className="mt-1 flex items-baseline gap-1.5">
            <span className="text-lg font-semibold tabular-nums text-[#f3f5f7]">
              {brainWorkoutStats.current_streak_days}d
            </span>
            <span className="text-[10px] text-[#98a4b5]">
              {brainWorkoutStats.workouts_7d} in 7d
            </span>
          </div>
        </button>

        <button
          type="button"
          onClick={() => setSubTab('memory')}
          className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3 text-left transition hover:border-[#2d3848]"
        >
          <p className="flex items-center gap-1 text-[11px] font-medium text-[#687588]">
            <Pin className="h-3 w-3 text-[#38bdf8]" />
            Pinned
          </p>
          <div className="mt-1 flex items-baseline gap-1.5">
            <span className="text-lg font-semibold tabular-nums text-[#f3f5f7]">
              {counts.pinned}
            </span>
            <span className="text-[10px] text-[#98a4b5]">Gemini context</span>
          </div>
        </button>
      </div>

      {/* Universal Search & Sub-Tabs */}
      <div className="space-y-2.5">
        {subTab !== 'vault' && subTab !== 'trackers' && subTab !== 'goal_map' && (
          <div className="flex items-center gap-2 rounded-xl border border-[#1f2733] bg-[#11151b] px-3 py-2 focus-within:border-[#22c58b]">
            <Search className="h-4 w-4 shrink-0 text-[#687588]" />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search memories, todos, workouts, exercises, or tags..."
              aria-label="Search Second Brain"
              className="w-full bg-transparent text-sm text-[#f3f5f7] outline-none placeholder:text-[#687588]"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery('')}
                aria-label="Clear search"
                className="text-[#687588] hover:text-[#f3f5f7]"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex flex-wrap rounded-xl border border-[#1f2733] bg-[#11151b] p-1 text-xs">
            {(
              [
                { id: 'all', label: `All (${activeItems.length})` },
                { id: 'todo', label: `Todos (${counts.openTodos})` },
                { id: 'workout', label: `Workouts (${counts.workouts})` },
                { id: 'memory', label: `Memories (${counts.memories})` },
              ] as const
            ).map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setSubTab(t.id)}
                className={`rounded-lg px-2.5 py-1 font-medium transition ${
                  subTab === t.id
                    ? 'bg-[#22c58b] text-[#06130e]'
                    : 'text-[#98a4b5] hover:text-[#f3f5f7]'
                }`}
              >
                {t.label}
              </button>
            ))}
            <button
              type="button"
              onClick={() => setSubTab('goal_map')}
              className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 font-medium transition ${
                subTab === 'goal_map'
                  ? 'bg-[#a855f7] text-white'
                  : 'text-[#c084fc] hover:bg-[#171d26]'
              }`}
            >
              <Compass className="h-3 w-3" />
              Goal Map
            </button>
            <button
              type="button"
              onClick={() => setSubTab('trackers')}
              className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 font-medium transition ${
                subTab === 'trackers'
                  ? 'bg-[#e5a54b] text-[#130d04]'
                  : 'text-[#e5a54b] hover:bg-[#171d26]'
              }`}
            >
              <TrendingUp className="h-3 w-3" />
              Trackers
            </button>
            <button
              type="button"
              onClick={() => setSubTab('vault')}
              className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 font-medium transition ${
                subTab === 'vault'
                  ? 'bg-[#38bdf8] text-[#04131d]'
                  : 'text-[#38bdf8] hover:bg-[#171d26]'
              }`}
            >
              <Lock className="h-3 w-3" />
              Vault
            </button>
          </div>

          {activeTag && (
            <button
              type="button"
              onClick={() => setActiveTag(null)}
              className="inline-flex items-center gap-1 rounded-full bg-[#22c58b]/15 px-2.5 py-1 text-xs font-medium text-[#22c58b]"
            >
              <Tag className="h-3 w-3" />#{activeTag}
              <X className="h-3 w-3" />
            </button>
          )}
          {subTab !== 'vault' && subTab !== 'trackers' && subTab !== 'goal_map' && (
            <button
              type="button"
              onClick={toggleRawRefs}
              className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium transition ${
                showRawRefs
                  ? 'border-[#e5a54b]/50 bg-[#e5a54b]/15 text-[#e5a54b]'
                  : 'border-[#1f2733] bg-[#11151b] text-[#687588] hover:text-[#f3f5f7]'
              }`}
            >
              <Archive className="h-3 w-3" />
              Raw Refs
            </button>
          )}
        </div>

        {subTab !== 'vault' && subTab !== 'trackers' && subTab !== 'goal_map' && pendingRawCount > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#e5a54b]/30 bg-[#e5a54b]/8 px-3 py-2 text-xs">
            <span className="text-[#f3f5f7]">
              <strong className="text-[#e5a54b]">{pendingRawCount}</strong> raw capture
              {pendingRawCount === 1 ? '' : 's'} ready for Gemini synthesis
            </span>
            <button
              type="button"
              onClick={() => {
                void navigator.clipboard?.writeText(
                  'Synthesize my Arca inbox into distilled Second Brain dossiers and archive the raw logs.',
                )
                setCopiedPrompt(true)
                window.setTimeout(() => setCopiedPrompt(false), 1800)
              }}
              className="inline-flex items-center gap-1 rounded-lg border border-[#e5a54b]/40 bg-[#090b0e] px-2.5 py-1 text-[11px] font-medium text-[#e5a54b] hover:bg-[#171d26]"
            >
              {copiedPrompt ? (
                <>
                  <Check className="h-3 w-3" /> Prompt Copied
                </>
              ) : (
                <>
                  <Copy className="h-3 w-3" /> Copy Gemini Prompt
                </>
              )}
            </button>
          </div>
        )}

        {subTab !== 'vault' && subTab !== 'trackers' && subTab !== 'goal_map' && showRawRefs && (
          <section className="rounded-xl border border-[#1f2733] bg-[#0d1015] p-3">
            <div className="mb-2 flex items-center justify-between">
              <h2 className="flex items-center gap-1.5 text-xs font-semibold text-[#e5a54b]">
                <Archive className="h-3.5 w-3.5" />
                Archived Raw References ({rawRefs.length})
              </h2>
              <button
                type="button"
                onClick={() => setShowRawRefs(false)}
                className="text-[11px] text-[#687588] hover:text-[#f3f5f7]"
              >
                Hide
              </button>
            </div>
            {rawRefsLoading ? (
              <p className="text-xs text-[#687588]">Loading raw references…</p>
            ) : rawRefs.length === 0 ? (
              <p className="text-xs text-[#687588]">
                No archived raw references yet — once Gemini synthesizes your raw inbox, original
                messages &amp; charts are preserved here.
              </p>
            ) : (
              <div className="space-y-2">{rawRefs.map(renderCard)}</div>
            )}
          </section>
        )}

        {subTab !== 'vault' && subTab !== 'trackers' && subTab !== 'goal_map' && topTags.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {topTags.map((tag) => (
              <button
                key={tag}
                type="button"
                onClick={() => setActiveTag((prev) => (prev === tag ? null : tag))}
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium transition ${
                  activeTag === tag
                    ? 'bg-[#22c58b]/20 text-[#22c58b] ring-1 ring-[#22c58b]/40'
                    : 'bg-[#11151b] text-[#687588] ring-1 ring-[#1f2733] hover:text-[#f3f5f7]'
                }`}
              >
                #{tag}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Pinned Memories Strip */}
      {(subTab === 'all' || subTab === 'memory') &&
        !query &&
        !activeTag &&
        pinnedItems.length > 0 && (
          <section className="rounded-xl border border-[#38bdf8]/25 bg-[#11151b] p-3.5">
            <div className="mb-2.5 flex items-center justify-between">
              <h2 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#38bdf8]">
                <Pin className="h-3.5 w-3.5" />
                Pinned · Gemini Always-Knows
              </h2>
              <span className="text-[11px] text-[#687588]">Loaded via brain_briefing</span>
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {pinnedItems.slice(0, 6).map((pm) => (
                <button
                  key={pm.id}
                  type="button"
                  onClick={() => openEditModal(pm)}
                  className="rounded-lg border border-[#1f2733] bg-[#090b0e] p-2.5 text-left transition hover:border-[#38bdf8]/40"
                >
                  <p className="truncate text-xs font-semibold text-[#f3f5f7]">{pm.title}</p>
                  {pm.content && (
                    <p className="mt-0.5 line-clamp-2 text-[11px] text-[#98a4b5]">{pm.content}</p>
                  )}
                </button>
              ))}
            </div>
          </section>
        )}

      {/* Workout PRs & Consistency Banner */}
      {subTab === 'workout' && brainWorkoutStats.exercise_prs.length > 0 && (
        <section className="rounded-xl border border-[#e5a54b]/25 bg-[#11151b] p-3.5">
          <div className="mb-2.5 flex items-center justify-between">
            <h2 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#e5a54b]">
              <Trophy className="h-3.5 w-3.5" />
              Personal Records ({brainWorkoutStats.workouts_30d} workouts in 30d)
            </h2>
          </div>
          <div className="flex flex-wrap gap-2">
            {brainWorkoutStats.exercise_prs.slice(0, 8).map((pr) => (
              <button
                key={pr.exercise}
                type="button"
                onClick={() => setQuery(pr.exercise)}
                className="rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-left text-xs transition hover:border-[#e5a54b]/40"
              >
                <span className="font-medium text-[#f3f5f7]">{pr.exercise}</span>
                <span className="ml-2 font-semibold tabular-nums text-[#22c58b]">
                  {pr.max_weight_kg != null
                    ? `${pr.max_weight_kg} kg`
                    : pr.max_distance_km != null
                      ? `${pr.max_distance_km} km`
                      : `${pr.sessions}×`}
                </span>
              </button>
            ))}
          </div>
        </section>
      )}

      {/* Main Feed, Goal Mind Map, Tracked Portfolios, or Zero-Knowledge Password Vault */}
      {subTab === 'goal_map' ? (
        <GoalMindMapPanel />
      ) : subTab === 'vault' ? (
        <VaultPanel />
      ) : subTab === 'trackers' ? (
        <TrackersPanel
          onSelectTicker={(sym) => {
            setSubTab('all')
            setQuery(sym)
          }}
        />
      ) : subTab === 'todo' ? (
        <div className="space-y-3">
          {openFilteredTodos.length === 0 ? (
            <div className="rounded-xl border border-dashed border-[#2d3848] bg-[#11151b] p-8 text-center">
              <p className="text-sm font-medium text-[#f3f5f7]">All caught up!</p>
              <p className="mt-1 text-xs text-[#687588]">
                Add a todo here or ask Gemini to remember an action item.
              </p>
            </div>
          ) : (
            <div className="space-y-2">{openFilteredTodos.map(renderCard)}</div>
          )}

          {doneFilteredTodos.length > 0 && (
            <div>
              <button
                type="button"
                onClick={() => setShowCompleted((v) => !v)}
                className="text-xs font-medium text-[#687588] hover:text-[#98a4b5]"
              >
                {showCompleted ? 'Hide' : 'Show'} completed ({doneFilteredTodos.length})
              </button>
              {showCompleted && (
                <div className="mt-2 space-y-2">{doneFilteredTodos.map(renderCard)}</div>
              )}
            </div>
          )}
        </div>
      ) : filteredItems.length === 0 ? (
        <div className="rounded-xl border border-dashed border-[#2d3848] bg-[#11151b] p-8 text-center">
          <p className="text-sm font-medium text-[#f3f5f7]">
            {query || activeTag ? 'No matching Brain entries' : 'Your Second Brain is ready'}
          </p>
          <p className="mt-1 text-xs text-[#687588]">
            {query || activeTag
              ? 'Try another keyword or clear your filters.'
              : 'Log a workout, save a memory, or ask Gemini App to store anything here.'}
          </p>
        </div>
      ) : (
        <div className="space-y-2.5">{filteredItems.map(renderCard)}</div>
      )}

      {/* Create / Edit Modal */}
      {modalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={editingId ? 'Edit Brain entry' : 'New Brain entry'}
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 backdrop-blur-xs sm:items-center sm:p-4"
        >
          <div className="max-h-[90dvh] w-full max-w-lg overflow-y-auto rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold text-[#f3f5f7]">
                {editingId ? 'Edit Brain Entry' : 'New Brain Entry'}
              </h2>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                aria-label="Close Brain modal"
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={handleSave} className="mt-4 space-y-3.5">
              {/* Type selector */}
              <div className="grid grid-cols-4 gap-1.5 rounded-xl bg-[#090b0e] p-1">
                {(['memory', 'todo', 'workout', 'note'] as const).map((t) => (
                  <button
                    key={t}
                    type="button"
                    onClick={() => {
                      setFormType(t)
                      if (t === 'workout' && !formDate) setFormDate(todayIso)
                      if (t === 'workout' && formExercises.length === 0) {
                        setFormExercises([
                          { name: '', sets: '3', reps: '8', weight_kg: '', distance_km: '' },
                        ])
                      }
                    }}
                    className={`rounded-lg py-1.5 text-xs font-medium capitalize transition ${
                      formType === t
                        ? 'bg-[#171d26] text-[#f3f5f7]'
                        : 'text-[#687588] hover:text-[#98a4b5]'
                    }`}
                  >
                    {t}
                  </button>
                ))}
              </div>

              <div>
                <label htmlFor="br-title" className="block text-xs font-medium text-[#98a4b5]">
                  Title
                </label>
                <input
                  id="br-title"
                  type="text"
                  required
                  value={formTitle}
                  onChange={(e) => setFormTitle(e.target.value)}
                  placeholder={
                    formType === 'todo'
                      ? 'e.g. Book MOT for car'
                      : formType === 'workout'
                        ? 'e.g. Push Day or 5K Easy Run'
                        : 'e.g. UK Passport & Travel Preferences'
                  }
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>

              <div>
                <label htmlFor="br-content" className="block text-xs font-medium text-[#98a4b5]">
                  Notes / Details
                </label>
                <textarea
                  id="br-content"
                  rows={3}
                  value={formContent}
                  onChange={(e) => setFormContent(e.target.value)}
                  placeholder="Details, markdown notes, or anything Gemini should remember..."
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>

              {/* Type-specific structured fields */}
              {formType === 'todo' && (
                <div className="grid grid-cols-3 gap-2.5">
                  <div>
                    <label htmlFor="br-due" className="block text-xs font-medium text-[#98a4b5]">
                      Due Date
                    </label>
                    <input
                      id="br-due"
                      type="date"
                      value={formDate}
                      onChange={(e) => setFormDate(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-2.5 py-2 text-xs text-[#f3f5f7]"
                    />
                  </div>
                  <div>
                    <label htmlFor="br-prio" className="block text-xs font-medium text-[#98a4b5]">
                      Priority
                    </label>
                    <select
                      id="br-prio"
                      value={formPriority}
                      onChange={(e) =>
                        setFormPriority(e.target.value as 'low' | 'medium' | 'high')
                      }
                      className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-2.5 py-2 text-xs text-[#f3f5f7]"
                    >
                      <option value="high">High</option>
                      <option value="medium">Medium</option>
                      <option value="low">Low</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="br-rec" className="block text-xs font-medium text-[#98a4b5]">
                      Repeat
                    </label>
                    <select
                      id="br-rec"
                      value={formRecurrence}
                      onChange={(e) =>
                        setFormRecurrence(
                          e.target.value as '' | 'daily' | 'weekly' | 'monthly',
                        )
                      }
                      className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-2.5 py-2 text-xs text-[#f3f5f7]"
                    >
                      <option value="">None</option>
                      <option value="daily">Daily</option>
                      <option value="weekly">Weekly</option>
                      <option value="monthly">Monthly</option>
                    </select>
                  </div>
                </div>
              )}

              {formType === 'workout' && (
                <div className="space-y-3 rounded-xl border border-[#1f2733] bg-[#090b0e] p-3">
                  <div className="grid grid-cols-3 gap-2">
                    <div>
                      <label className="block text-[11px] text-[#98a4b5]">Date</label>
                      <input
                        type="date"
                        value={formDate}
                        onChange={(e) => setFormDate(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs text-[#f3f5f7]"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] text-[#98a4b5]">Type</label>
                      <select
                        value={formWorkoutType}
                        onChange={(e) => setFormWorkoutType(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs capitalize text-[#f3f5f7]"
                      >
                        {WORKOUT_TYPES.map((wt) => (
                          <option key={wt} value={wt}>
                            {wt}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="grid grid-cols-2 gap-1.5">
                      <div>
                        <label className="block text-[11px] text-[#98a4b5]">Min</label>
                        <input
                          type="number"
                          min="1"
                          placeholder="45"
                          value={formDuration}
                          onChange={(e) => setFormDuration(e.target.value)}
                          className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs text-[#f3f5f7]"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] text-[#98a4b5]">RPE</label>
                        <input
                          type="number"
                          min="1"
                          max="10"
                          placeholder="8"
                          value={formRpe}
                          onChange={(e) => setFormRpe(e.target.value)}
                          className="mt-1 w-full rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs text-[#f3f5f7]"
                        />
                      </div>
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="text-[11px] font-medium text-[#98a4b5]">Exercises</span>
                      <button
                        type="button"
                        onClick={() =>
                          setFormExercises((prev) => [
                            ...prev,
                            { name: '', sets: '3', reps: '8', weight_kg: '', distance_km: '' },
                          ])
                        }
                        className="text-[11px] font-medium text-[#22c58b] hover:underline"
                      >
                        + Add exercise
                      </button>
                    </div>
                    {formExercises.map((ex, idx) => (
                      <div key={idx} className="grid grid-cols-12 gap-1.5">
                        <input
                          type="text"
                          placeholder="Exercise (e.g. Bench Press)"
                          value={ex.name}
                          onChange={(e) =>
                            setFormExercises((prev) =>
                              prev.map((r, i) => (i === idx ? { ...r, name: e.target.value } : r)),
                            )
                          }
                          className="col-span-5 rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs text-[#f3f5f7]"
                        />
                        <input
                          type="number"
                          placeholder="Sets"
                          value={ex.sets}
                          onChange={(e) =>
                            setFormExercises((prev) =>
                              prev.map((r, i) => (i === idx ? { ...r, sets: e.target.value } : r)),
                            )
                          }
                          className="col-span-2 rounded-lg border border-[#1f2733] bg-[#11151b] px-1.5 py-1.5 text-xs text-[#f3f5f7]"
                        />
                        <input
                          type="number"
                          placeholder="Reps"
                          value={ex.reps}
                          onChange={(e) =>
                            setFormExercises((prev) =>
                              prev.map((r, i) => (i === idx ? { ...r, reps: e.target.value } : r)),
                            )
                          }
                          className="col-span-2 rounded-lg border border-[#1f2733] bg-[#11151b] px-1.5 py-1.5 text-xs text-[#f3f5f7]"
                        />
                        <input
                          type="number"
                          step="0.5"
                          placeholder="kg"
                          value={ex.weight_kg}
                          onChange={(e) =>
                            setFormExercises((prev) =>
                              prev.map((r, i) =>
                                i === idx ? { ...r, weight_kg: e.target.value } : r,
                              ),
                            )
                          }
                          className="col-span-2 rounded-lg border border-[#1f2733] bg-[#11151b] px-1.5 py-1.5 text-xs text-[#f3f5f7]"
                        />
                        <button
                          type="button"
                          onClick={() =>
                            setFormExercises((prev) => prev.filter((_, i) => i !== idx))
                          }
                          aria-label="Remove exercise row"
                          className="col-span-1 flex items-center justify-center text-[#687588] hover:text-[#f06464]"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="br-tags" className="block text-xs font-medium text-[#98a4b5]">
                    Tags (comma-separated)
                  </label>
                  <input
                    id="br-tags"
                    type="text"
                    value={formTags}
                    onChange={(e) => setFormTags(e.target.value)}
                    placeholder="gym, travel, health"
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                  />
                </div>
                <div>
                  <label htmlFor="br-kw" className="block text-xs font-medium text-[#98a4b5]">
                    Recall Keywords (optional)
                  </label>
                  <input
                    id="br-kw"
                    type="text"
                    value={formKeywords}
                    onChange={(e) => setFormKeywords(e.target.value)}
                    placeholder="synonyms for search"
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2.5 text-xs">
                <div className="flex items-center gap-2">
                  <span className="text-[#98a4b5]">Visibility:</span>
                  <button
                    type="button"
                    onClick={() => setFormVisibility('solo')}
                    className={`rounded-full px-2.5 py-0.5 font-medium ${
                      formVisibility === 'solo'
                        ? 'bg-[#22c58b] text-[#06130e]'
                        : 'bg-[#171d26] text-[#98a4b5]'
                    }`}
                  >
                    Solo
                  </button>
                  <button
                    type="button"
                    onClick={() => setFormVisibility('household')}
                    className={`rounded-full px-2.5 py-0.5 font-medium ${
                      formVisibility === 'household'
                        ? 'bg-[#22c58b] text-[#06130e]'
                        : 'bg-[#171d26] text-[#98a4b5]'
                    }`}
                  >
                    Household
                  </button>
                </div>

                {formType !== 'todo' && (
                  <label className="flex items-center gap-1.5 text-[#98a4b5]">
                    <input
                      type="checkbox"
                      checked={formPinned}
                      onChange={(e) => setFormPinned(e.target.checked)}
                      className="h-3.5 w-3.5 accent-[#38bdf8]"
                    />
                    Pin for Gemini
                  </label>
                )}
              </div>

              <button
                type="submit"
                className="w-full rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] transition hover:bg-[#1eb37d]"
              >
                {editingId ? 'Save Changes' : 'Save to Second Brain'}
              </button>
            </form>
          </div>
        </div>
      )}

      {lightboxImg && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 p-4 backdrop-blur-xs"
          onClick={() => setLightboxImg(null)}
        >
          <div
            className="relative max-h-[90vh] max-w-3xl overflow-hidden rounded-2xl border border-[#1f2733] bg-[#11151b] p-3"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-2 flex items-center justify-between gap-3 px-1">
              <p className="truncate text-xs font-medium text-[#f3f5f7]">{lightboxImg.title}</p>
              <div className="flex items-center gap-2">
                <a
                  href={lightboxImg.url}
                  download={lightboxImg.filename}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-2 py-1 text-[11px] text-[#22c58b] hover:border-[#22c58b]"
                >
                  <Download className="h-3 w-3" /> Open
                </a>
                <button
                  type="button"
                  onClick={() => setLightboxImg(null)}
                  aria-label="Close image preview"
                  className="rounded-lg p-1 text-[#98a4b5] hover:bg-[#171d26] hover:text-[#f3f5f7]"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>
            <img
              src={lightboxImg.url}
              alt={lightboxImg.title}
              className="max-h-[78vh] w-auto rounded-lg object-contain"
            />
          </div>
        </div>
      )}
    </div>
  )
}
