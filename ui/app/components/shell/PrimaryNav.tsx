'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import {
  Activity,
  Cpu,
  Database,
  FlaskConical,
  GitBranch,
  MessageSquare,
  MoonStar,
  Radio,
  TrendingUp,
} from 'lucide-react'
import {
  NAV_GROUPS,
  PRIMARY_NAV,
  isPrimaryNavActive,
  type NavIconId,
} from './primary-nav'

const ICONS: Record<NavIconId, React.ComponentType<{ className?: string }>> = {
  chat: MessageSquare,
  overview: Activity,
  chemistry: FlaskConical,
  memory: Database,
  freetime: MoonStar,
  trace: GitBranch,
  history: TrendingUp,
  events: Radio,
  system: Cpu,
}

export function PrimaryNav({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname()

  return (
    <div className="space-y-4">
      {NAV_GROUPS.map((group) => {
        const items = PRIMARY_NAV.filter((i) => i.group === group.id)
        return (
          <div key={group.id} className="space-y-1">
            <div className="px-2.5 label text-[9.5px] opacity-75">{group.heading}</div>
            <div className="space-y-0.5">
              {items.map((item) => {
                const active = isPrimaryNavActive(pathname, item)
                const Icon = ICONS[item.icon]
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className="side-link"
                    data-active={active ? 'true' : 'false'}
                    aria-current={active ? 'page' : undefined}
                    onClick={onNavigate}
                  >
                    <Icon className="side-link-icon" aria-hidden />
                    <span className="truncate">{item.label}</span>
                  </Link>
                )
              })}
            </div>
          </div>
        )
      })}
    </div>
  )
}
