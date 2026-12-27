import { Loader2 } from 'lucide-react'
import { cn } from '@/lib/utils'

type Tone = 'loading' | 'empty' | 'error' | 'info'

export function offlineDetail(error: string | null | undefined, fallback: string): string {
  if (!error) return fallback
  const bare = error.trim()
  if (/^\d{3}:?\s*$/.test(bare)) return fallback
  return bare
}

export function StateNotice({
  tone = 'empty',
  title,
  detail,
  compact = false,
  bare = false,
  className,
}: {
  tone?: Tone
  title: string
  detail?: string
  compact?: boolean
  bare?: boolean
  className?: string
}) {
  return (
    <div
      className={cn('state', compact && 'state-compact', bare && 'state-bare', className)}
      data-tone={tone}
      role={tone === 'error' ? 'alert' : 'status'}
    >
      {tone === 'loading' ? (
        <Loader2 className="h-4 w-4 animate-spin text-accent shrink-0 mt-0.5" aria-hidden />
      ) : null}
      <div className="state-copy">
        <p className="state-title">{title}</p>
        {detail ? <p className="state-detail">{detail}</p> : null}
      </div>
    </div>
  )
}
