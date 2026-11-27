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
}

export function SparklineChart({
  labels,
  series,
  height = 132,
  ariaLabel,
}: SparklineChartProps) {
  const width = 360
  const padX = 8
  const padY = 12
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
  const minVal = Math.min(...allValues)
  const maxVal = Math.max(...allValues)
  const range = maxVal - minVal || 1

  const toCoords = (values: number[]) =>
    values.map((v, i) => {
      const x = padX + (i / Math.max(1, values.length - 1)) * (width - padX * 2)
      const y = height - padY - ((v - minVal) / range) * (height - padY * 2)
      return { x, y }
    })

  return (
    <div className="w-full">
      <svg
        role="img"
        aria-label={ariaLabel}
        viewBox={`0 0 ${width} ${height}`}
        className="w-full overflow-visible"
        preserveAspectRatio="none"
      >
        <defs>
          <linearGradient id="arcaAreaFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#22c58b" stopOpacity="0.28" />
            <stop offset="100%" stopColor="#22c58b" stopOpacity="0.0" />
          </linearGradient>
        </defs>

        {[0.25, 0.5, 0.75].map((pct) => (
          <line
            key={pct}
            x1={padX}
            x2={width - padX}
            y1={padY + pct * (height - padY * 2)}
            y2={padY + pct * (height - padY * 2)}
            stroke="#1f2733"
            strokeDasharray="3 4"
            strokeWidth="1"
          />
        ))}

        {series.map((line) => {
          const pts = toCoords(line.values)
          const pathD = pts
            .map((p, idx) => `${idx === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`)
            .join(' ')
          const areaD = `${pathD} L ${pts[pts.length - 1].x.toFixed(1)} ${(height - padY).toFixed(1)} L ${pts[0].x.toFixed(1)} ${(height - padY).toFixed(1)} Z`
          const last = pts[pts.length - 1]

          return (
            <g key={line.label}>
              {line.fill && <path d={areaD} fill="url(#arcaAreaFill)" />}
              <path
                d={pathD}
                fill="none"
                stroke={line.color}
                strokeWidth="2.25"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <circle cx={last.x} cy={last.y} r="3.5" fill={line.color} />
            </g>
          )
        })}
      </svg>

      <div className="mt-1 flex justify-between px-1 text-[11px] text-[#687588]">
        {labels.map((lbl) => (
          <span key={lbl}>{lbl}</span>
        ))}
      </div>
    </div>
  )
}
