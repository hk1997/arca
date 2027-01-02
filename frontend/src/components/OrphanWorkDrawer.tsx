import { useMemo, useState } from 'react'
import {
  Archive,
  CalendarClock,
  CheckCircle2,
  Link2,
  RefreshCw,
  Unlink,
  X,
} from 'lucide-react'
import {
  type GoalMapNode,
  type OrphanResolveAction,
  type OrphanTodoItem,
  type WeeklyOrphanSweep,
} from '../data/mockData'

interface OrphanWorkDrawerProps {
  open: boolean
  orphans: OrphanTodoItem[]
  openTodosCount: number
  orphanRatioPct: number
  latestSweep: WeeklyOrphanSweep | null
  linkableNodes: GoalMapNode[]
  onClose: () => void
  onResolve: (
    todoId: string,
    action: OrphanResolveAction,
    opts?: { goalNodeId?: string; deferDays?: number },
  ) => Promise<void>
  onRunSweep: () => Promise<void>
}

export function OrphanWorkDrawer({
  open,
  orphans,
  openTodosCount,
  orphanRatioPct,
  latestSweep,
  linkableNodes,
  onClose,
  onResolve,
  onRunSweep,
}: OrphanWorkDrawerProps) {
  const [selectedTargets, setSelectedTargets] = useState<Record<string, string>>({})
  const [busyId, setBusyId] = useState<string | null>(null)
  const [sweeping, setSweeping] = useState(false)

  const sortedNodes = useMemo(
    () =>
      linkableNodes
        .filter((n) => n.status !== 'archived' && (n.tier === 'pillar' || n.tier === 'milestone'))
        .sort((a, b) => {
          if (a.tier !== b.tier) return a.tier === 'pillar' ? -1 : 1
          return a.title.localeCompare(b.title)
        }),
    [linkableNodes],
  )

  if (!open) return null

  const defaultTargetId = sortedNodes[0]?.id ?? ''

  const handleAction = async (
    todoId: string,
    action: OrphanResolveAction,
    goalNodeId?: string,
  ) => {
    if (busyId) return
    setBusyId(todoId)
    try {
      await onResolve(todoId, action, {
        ...(action === 'link' ? { goalNodeId } : {}),
        ...(action === 'defer' ? { deferDays: 7 } : {}),
      })
    } finally {
      setBusyId(null)
    }
  }

  const handleSweep = async () => {
    if (sweeping) return
    setSweeping(true)
    try {
      await onRunSweep()
    } finally {
      setSweeping(false)
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="orphan-drawer-title"
      data-testid="orphan-work-drawer"
      className="fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-xs"
    >
      <div className="flex h-full w-full max-w-md flex-col border-l border-[#1f2733] bg-[#11151b] shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between gap-2 border-b border-[#1f2733] p-4">
          <div>
            <p className="inline-flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-[#e5a54b]">
              <Unlink className="h-3 w-3" />
              HBR Orphan Work Audit
            </p>
            <h2 id="orphan-drawer-title" className="mt-0.5 text-sm font-semibold text-[#f3f5f7]">
              Unlinked Second Brain Todos ({orphans.length})
            </h2>
            <p className="mt-0.5 text-[11px] text-[#687588]">
              {orphans.length} of {openTodosCount} open todos ({orphanRatioPct.toFixed(0)}%) are
              unconnected to any Goal Mind Map branch.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close orphan work drawer"
            className="rounded-lg p-1.5 text-[#687588] hover:bg-[#171d26] hover:text-[#f3f5f7]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Weekly Sweep Summary Strip */}
        <div className="flex items-center justify-between gap-2 border-b border-[#1f2733] bg-[#090b0e] px-4 py-2.5 text-[11px]">
          <span className="text-[#98a4b5]">
            {latestSweep
              ? `Last sweep: ${latestSweep.sweptAt.slice(0, 16).replace('T', ' ')} UTC (${latestSweep.orphanCount} orphans)`
              : 'Weekly sweep runs Sunday 18:00 UTC'}
          </span>
          <button
            type="button"
            onClick={() => void handleSweep()}
            disabled={sweeping}
            className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1 text-[11px] font-medium text-[#38bdf8] hover:border-[#38bdf8]/40 disabled:opacity-50"
          >
            <RefreshCw className={`h-3 w-3 ${sweeping ? 'animate-spin' : ''}`} />
            Run Sweep
          </button>
        </div>

        {/* Orphan List */}
        <div className="flex-1 space-y-2.5 overflow-y-auto p-4">
          {orphans.length === 0 ? (
            <div className="flex flex-col items-center justify-center rounded-xl border border-[#22c58b]/30 bg-[#22c58b]/10 p-6 text-center">
              <CheckCircle2 className="h-6 w-6 text-[#22c58b]" />
              <p className="mt-2 text-xs font-semibold text-[#f3f5f7]">
                Zero Orphan Busywork Detected
              </p>
              <p className="mt-1 text-[11px] text-[#98a4b5]">
                Every open Second Brain todo is wired to an active strategic branch or milestone.
              </p>
            </div>
          ) : (
            orphans.map((todo) => {
              const chosenNodeId = selectedTargets[todo.id] ?? defaultTargetId
              const isBusy = busyId === todo.id
              return (
                <div
                  key={todo.id}
                  data-testid={`orphan-todo-${todo.id}`}
                  className="space-y-2.5 rounded-xl border border-[#1f2733] bg-[#090b0e] p-3"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-xs font-semibold text-[#f3f5f7]">{todo.title}</p>
                      {todo.content && (
                        <p className="mt-0.5 line-clamp-2 text-[11px] text-[#687588]">
                          {todo.content}
                        </p>
                      )}
                    </div>
                    <span
                      className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                        todo.priority === 'high'
                          ? 'bg-[#f06464]/15 text-[#f06464]'
                          : todo.priority === 'medium'
                            ? 'bg-[#e5a54b]/15 text-[#e5a54b]'
                            : 'bg-[#171d26] text-[#98a4b5]'
                      }`}
                    >
                      {todo.priority}
                    </span>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-[#687588]">
                    {todo.date && (
                      <span
                        className={todo.isOverdue ? 'font-semibold text-[#f06464]' : 'text-[#98a4b5]'}
                      >
                        Due {todo.date}
                        {todo.isOverdue ? ' (Overdue)' : ''}
                      </span>
                    )}
                    {todo.deferralCount > 0 && (
                      <span className="rounded bg-[#e5a54b]/15 px-1.5 py-0.5 font-medium text-[#e5a54b]">
                        Deferred ×{todo.deferralCount}
                      </span>
                    )}
                    {todo.tags.map((tag) => (
                      <span
                        key={tag}
                        className="rounded bg-[#171d26] px-1.5 py-0.5 text-[#98a4b5]"
                      >
                        #{tag}
                      </span>
                    ))}
                  </div>

                  {/* Quick Link Row */}
                  {sortedNodes.length > 0 && (
                    <div className="flex items-center gap-1.5">
                      <select
                        aria-label={`Select goal branch for ${todo.title}`}
                        value={chosenNodeId}
                        onChange={(e) =>
                          setSelectedTargets((prev) => ({
                            ...prev,
                            [todo.id]: e.target.value,
                          }))
                        }
                        className="min-w-0 flex-1 rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-[11px] text-[#f3f5f7]"
                      >
                        {sortedNodes.map((n) => (
                          <option key={n.id} value={n.id}>
                            [{n.tier === 'pillar' ? 'Pillar' : 'Milestone'}] {n.title}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        disabled={isBusy || !chosenNodeId}
                        onClick={() => void handleAction(todo.id, 'link', chosenNodeId)}
                        className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-[#22c58b] px-2.5 py-1.5 text-[11px] font-semibold text-[#06130e] hover:bg-[#1eb37d] disabled:opacity-40"
                      >
                        <Link2 className="h-3 w-3" />
                        Link
                      </button>
                    </div>
                  )}

                  {/* Defer / Prune Row */}
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleAction(todo.id, 'defer')}
                      className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg border border-[#1f2733] bg-[#11151b] py-1.5 text-[11px] font-medium text-[#98a4b5] hover:border-[#e5a54b]/50 hover:text-[#e5a54b] disabled:opacity-40"
                    >
                      <CalendarClock className="h-3 w-3" />
                      Defer +7d
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleAction(todo.id, 'archive')}
                      className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg border border-[#1f2733] bg-[#11151b] py-1.5 text-[11px] font-medium text-[#98a4b5] hover:border-[#f06464]/50 hover:text-[#f06464] disabled:opacity-40"
                    >
                      <Archive className="h-3 w-3" />
                      Archive / Prune
                    </button>
                  </div>
                </div>
              )
            })
          )}
        </div>
      </div>
    </div>
  )
}
