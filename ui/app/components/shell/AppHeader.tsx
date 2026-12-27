'use client'

import Link from 'next/link'
import { cn } from '@/lib/utils'
import { MinaMark } from '@/app/components/MinaMark'

type Status = 'live' | 'busy' | 'sleep' | 'off'

type Props = {
  title: string
  subtitle?: string
  status?: Status
  statusLabel?: string
  onStatusClick?: () => void
  statusExpanded?: boolean
  menu?: React.ReactNode
  actions?: React.ReactNode
  className?: string
}

const DEFAULT_LABEL: Record<Status, string> = {
  live: 'Present',
  busy: 'Thinking',
  sleep: 'Sleeping',
  off: 'Offline',
}

export function AppHeader({
  title,
  subtitle,
  status = 'off',
  statusLabel,
  onStatusClick,
  statusExpanded = false,
  menu,
  actions,
  className,
}: Props) {
  const label = statusLabel ?? DEFAULT_LABEL[status]

  return (
    <header className={cn('app-header', className)}>
      <div className="flex items-center gap-2.5 min-w-0">
        {menu}
        <Link
          href="/"
          aria-label="Mina"
          className="flex md:hidden items-center gap-2 shrink-0 no-underline"
        >
          <MinaMark className="h-6 w-6" />
        </Link>
        <div className="min-w-0">
          <div className="flex items-baseline gap-2.5 min-w-0">
            <span className="text-[13.5px] font-medium tracking-tight text-[var(--text)] truncate">
              {title}
            </span>
            {subtitle && (
              <span className="hidden lg:inline text-[11.5px] text-muted truncate">
                {subtitle}
              </span>
            )}
          </div>
        </div>
      </div>

      <div className="flex items-center gap-1.5 sm:gap-2 min-w-0">
        <button
          type="button"
          className="status-pill"
          data-tone={status}
          onClick={onStatusClick}
          aria-haspopup="dialog"
          aria-expanded={statusExpanded}
          aria-label={`Presence: ${label}`}
        >
          <span className={cn('dot', status === 'busy' && 'dot-pulse')} />
          <span className="truncate max-w-[9rem]">{label}</span>
        </button>
        {actions}
      </div>
    </header>
  )
}
