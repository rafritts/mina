import { cn } from '@/lib/utils'

export function AppRoot({
  children,
  mood = 'present',
  className,
}: {
  children: React.ReactNode
  mood?: string
  className?: string
}) {
  return (
    <div className={cn('app-root', className)} data-mood={mood}>
      <div className="app-frame">{children}</div>
    </div>
  )
}
