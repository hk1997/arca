import { useState } from 'react'

interface SeriesLine {
  label: string
  values: number[]
  color: string
  fill?: boolean
}

interface SparklineChartProps {
  labels: string[]
  series: SeriesLine[]
  height?: number
  ariaLabel: string
  baselineValue?: number
  formatY?: (val: number) => string
}

export function SparklineChart({
  labels,
  series,
  height = 148,
  ariaLabel,
  baselineValue,
  formatY,
}: SparklineChartProps) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)
  const width = 380
  const padLeft = formatY ? 42 : 10
  const padRight = 10
  const padY = 14

  const allValues = series.flatMap((s) => s.values)
  if (allValues.length === 0) {
    return (
      <div
        role="img"
        aria-label={ariaLabel}
        className="flex h-28 items-center justify-center rounded-lg border border-dashed border-[#1f2733] text-xs text-[#687588]"
      >
        No history data yet
      </div>
    )
  }

  const rawMin = Math.min(...allValues, ...(baselineValue !== undefined ? [baselineValue] : []))
  const rawMax = Math.max(...allValues, ...(baselineValue !== undefined ? [baselineValue] : []))
  const padVal = (rawMax - rawMin) * 0.08 || 1
  const minVal = rawMin - padVal
  const maxVal = rawMax + padVal
  const range = maxVal - minVal || 1

  const plotW = width - padLeft - padRight
  const plotH = height - padY * 2
  const pointCount = Math.max(...series.map((s) => s.values.length), 1)

  const xFor = (i: number, total: number) =>
    padLeft + (i / Math.max(1, total - 1)) * plotW
  const yFor = (v: number) => height - padY - ((v - minVal) / range) * plotH

  const toCoords = (values: number[]) =>
    values.map((v, i) => ({ x: xFor(i, values.length), y: yFor(v) }))

  const yTicks = [maxVal, (maxVal + minVal) / 2, minVal]
  const activeIdx = hoverIdx !== null && hoverIdx < pointCount ? hoverIdx : null

  return (
    <div className="w-full select-none">
      {activeIdx !== null && (
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-[11px] tabular-nums">
          <span className="font-medium text-[#98a4b5]">{labels[activeIdx] ?? ''}</span>
          <div className="flex flex-wrap gap-3">
            {series.map((s) => {
              const val = s.values[activeIdx]
              if (val === undefined) return null
              return (
                <span key={s.label} style={{ color: s.color }} className="font-semibold">
                  {s.label}: {formatY ? formatY(val) : val.toFixed(1)}
                </span>
              )
            })}
          </div>
        </div>
      )}

      <svg
        role="img"
        aria-label={ariaLabel}
        viewBox={`0 0 ${width} ${height}`}
        className="w-full overflow-visible"
        onMouseLeave={() => setHoverIdx(null)}
      >
        <defs>
          <linearGradient id="arcaAreaFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#22c58b" stopOpacity="0.26" />
            <stop offset="100%" stopColor="#22c58b" stopOpacity="0.0" />
          </linearGradient>
        </defs>

        {/* Horizontal gridlines + Y-axis labels */}
        {yTicks.map((tick, idx) => {
          const y = yFor(tick)
          return (
            <g key={idx}>
              <line
                x1={padLeft}
                x2={width - padRight}
                y1={y}
                y2={y}
                stroke="#1f2733"
                strokeDasharray="3 4"
                strokeWidth="1"
              />
              {formatY && (
                <text
                  x={padLeft - 6}
                  y={y + 3}
                  textAnchor="end"
                  fill="#687588"
                  fontSize="9.5"
                  fontFamily="ui-monospace, SFMono-Regular, monospace"
                >
                  {formatY(tick)}
                </text>
              )}
            </g>
          )
        })}

        {/* Baseline reference line (e.g. Base = 100) */}
        {baselineValue !== undefined && (
          <line
            x1={padLeft}
            x2={width - padRight}
            y1={yFor(baselineValue)}
            y2={yFor(baselineValue)}
            stroke="#475569"
            strokeDasharray="4 3"
            strokeWidth="1.2"
          />
        )}

        {/* Active hover vertical crosshair */}
        {activeIdx !== null && (
          <line
            x1={xFor(activeIdx, pointCount)}
            x2={xFor(activeIdx, pointCount)}
            y1={padY}
            y2={height - padY}
            stroke="#334155"
            strokeWidth="1"
          />
        )}

        {series.map((line) => {
          const pts = toCoords(line.values)
          const pathD = pts
            .map((p, idx) => `${idx === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`)
            .join(' ')
          const areaD = `${pathD} L ${pts[pts.length - 1].x.toFixed(1)} ${(height - padY).toFixed(1)} L ${pts[0].x.toFixed(1)} ${(height - padY).toFixed(1)} Z`
          const focusPt = activeIdx !== null ? pts[activeIdx] : pts[pts.length - 1]

          return (
            <g key={line.label}>
              {line.fill && <path d={areaD} fill="url(#arcaAreaFill)" />}
              <path
                d={pathD}
                fill="none"
                stroke={line.color}
                strokeWidth={line.label === 'Portfolio' || series.length === 1 ? '2.4' : '1.75'}
                strokeLinecap="round"
                strokeLinejoin="round"
                opacity={line.label === 'Portfolio' || series.length === 1 ? 1 : 0.85}
              />
              {focusPt && (
                <circle
                  cx={focusPt.x}
                  cy={focusPt.y}
                  r={activeIdx !== null ? '4' : '3.2'}
                  fill={line.color}
                  stroke="#090b0e"
                  strokeWidth="1.2"
                />
              )}
            </g>
          )
        })}

        {/* Invisible interactive hit zones for crisp hover / tap inspection */}
        {Array.from({ length: pointCount }).map((_, idx) => {
          const colW = plotW / Math.max(1, pointCount)
          const cx = xFor(idx, pointCount)
          return (
            <rect
              key={idx}
              x={Math.max(padLeft, cx - colW / 2)}
              y={0}
              width={colW}
              height={height}
              fill="transparent"
              className="cursor-crosshair"
              onMouseEnter={() => setHoverIdx(idx)}
              onClick={() => setHoverIdx((prev) => (prev === idx ? null : idx))}
            />
          )
        })}
      </svg>

      <div
        className="mt-1 flex justify-between text-[10.5px] tabular-nums text-[#687588]"
        style={{ paddingLeft: `${formatY ? 34 : 4}px`, paddingRight: '4px' }}
      >
        {labels.map((lbl, idx) => {
          // Keep mobile x-axis uncluttered if many labels
          const show =
            labels.length <= 7 ||
            idx === 0 ||
            idx === labels.length - 1 ||
            idx % Math.ceil(labels.length / 6) === 0
          return (
            <span key={`${lbl}-${idx}`} className={show ? '' : 'hidden sm:inline'}>
              {lbl}
            </span>
          )
        })}
      </div>
    </div>
  )
}
