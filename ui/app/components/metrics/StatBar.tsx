import { Chip, chipTone } from '../Chip'
import { getChemLabel, DISPLAY_RANGES } from '../../lib/labels'
import type { ChemicalEntry } from '../../lib/api'

interface Props {
  field: string
  entry: ChemicalEntry
}

function formatValue(value: number): string {
  if (value < 0.1) return value.toFixed(3)
  if (value < 10) return value.toFixed(2)
  if (value < 100) return value.toFixed(1)
  return String(Math.round(value))
}

export function StatBar({ field, entry }: Props) {
  const labelEntry = getChemLabel(entry)
  const range = DISPLAY_RANGES[field]
  const max = entry.norm_max ?? range?.max ?? Math.max(entry.value * 3, 1)
  const min = range?.min ?? 0
  const pct = Math.min(100, Math.max(0, ((entry.value - min) / (max - min || 1)) * 100))
  const setpointVal = entry.setpoint_10 ?? entry.setpoint
  const setpointPct =
    setpointVal != null
      ? Math.min(100, Math.max(0, ((setpointVal - min) / (max - min || 1)) * 100))
      : null
  const gap = entry.gap
  const gapStr =
    gap === undefined
      ? null
      : Math.abs(gap) < 0.05
        ? 'on target'
        : `${gap > 0 ? '+' : ''}${gap.toFixed(1)} vs target`

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[12.5px] font-medium capitalize text-[var(--text)]">
          {field.replace(/_/g, ' ')}
        </span>
        <div className="flex items-center gap-2">
          {labelEntry && (
            <Chip tone={chipTone(labelEntry.color)}>{labelEntry.name}</Chip>
          )}
          <span className="text-xs mono text-[var(--text)]">
            {formatValue(entry.value)}
            <span className="text-faint ml-0.5">{entry.unit}</span>
          </span>
        </div>
      </div>

      <div className="relative py-0.5">
        <div className="metric-track" style={{ height: 5 }}>
          <div
            className="metric-fill"
            data-tone={labelEntry?.color ?? 'neutral'}
            style={{ width: `${pct}%` }}
          />
        </div>
        {setpointPct !== null && (
          <div
            className="absolute top-0 bottom-0 w-[2px] rounded-full bg-[var(--text)] opacity-45 pointer-events-none"
            style={{ left: `calc(${setpointPct}% - 1px)` }}
            title={`Setpoint ${setpointVal?.toFixed(1)}`}
          />
        )}
      </div>

      <div className="flex items-center justify-between gap-2">
        {labelEntry?.implication ? (
          <p className="text-[11px] text-muted m-0 leading-snug flex-1">
            {labelEntry.implication}
          </p>
        ) : (
          <span />
        )}
        {gapStr && (
          <span
            className="mono text-[10px] text-faint shrink-0"
            title="Gap vs circadian-adjusted target"
          >
            {gapStr}
          </span>
        )}
      </div>
    </div>
  )
}
