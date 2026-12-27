export type NavGroupId = 'converse' | 'state' | 'observe'

export type NavIconId =
  | 'chat'
  | 'overview'
  | 'chemistry'
  | 'memory'
  | 'freetime'
  | 'trace'
  | 'history'
  | 'events'
  | 'system'

export type PrimaryNavItem = {
  href: string
  label: string
  subtitle: string
  group: NavGroupId
  icon: NavIconId
  exact?: boolean
}

export const NAV_GROUPS: { id: NavGroupId; heading: string }[] = [
  { id: 'converse', heading: 'Converse' },
  { id: 'state', heading: 'Living state' },
  { id: 'observe', heading: 'Observability' },
]

export const PRIMARY_NAV: PrimaryNavItem[] = [
  {
    href: '/',
    label: 'Chat',
    subtitle: 'Conversation & live formulation',
    group: 'converse',
    icon: 'chat',
    exact: true,
  },
  {
    href: '/admin',
    label: 'Overview',
    subtitle: 'Interoception, felt state & recent activity',
    group: 'state',
    icon: 'overview',
    exact: true,
  },
  {
    href: '/admin/neuro',
    label: 'Chemistry',
    subtitle: 'Core 10 tonic editors, phasic queue & receptors',
    group: 'state',
    icon: 'chemistry',
  },
  {
    href: '/admin/memory',
    label: 'Memories',
    subtitle: 'Short-term window, RAG, KAG reflections & relationships',
    group: 'state',
    icon: 'memory',
  },
  {
    href: '/admin/freetime',
    label: 'Free time',
    subtitle: 'Autonomous sessions, diary & tools',
    group: 'state',
    icon: 'freetime',
  },
  {
    href: '/admin/context',
    label: 'Turn trace',
    subtitle: 'Full pillar assembly & prompt dump',
    group: 'observe',
    icon: 'trace',
  },
  {
    href: '/admin/history',
    label: 'History',
    subtitle: 'Chemical & mood trajectories',
    group: 'observe',
    icon: 'history',
  },
  {
    href: '/admin/events',
    label: 'Events',
    subtitle: 'Stimuli, responses & tool log',
    group: 'observe',
    icon: 'events',
  },
  {
    href: '/admin/system',
    label: 'System',
    subtitle: 'Build, runtime & token telemetry',
    group: 'observe',
    icon: 'system',
  },
]

export function isPrimaryNavActive(pathname: string, item: PrimaryNavItem): boolean {
  if (item.exact) return pathname === item.href
  return pathname === item.href || pathname.startsWith(`${item.href}/`)
}

export function activeNavItem(pathname: string): PrimaryNavItem {
  return PRIMARY_NAV.find((item) => isPrimaryNavActive(pathname, item)) ?? PRIMARY_NAV[0]
}
