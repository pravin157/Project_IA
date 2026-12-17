import type { ReactNode } from 'react';
import type { LucideIcon } from 'lucide-react';

interface StateMessageProps {
  icon: LucideIcon;
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  tone?: 'neutral' | 'error';
}

/** Empty / not-found / error state in the dashboard style. */
export function StateMessage({ icon: Icon, title, description, action, tone = 'neutral' }: StateMessageProps) {
  return (
    <div className="flex flex-col items-center px-6 py-16 text-center" role={tone === 'error' ? 'alert' : undefined}>
      <div className={`mb-4 rounded-2xl border p-4 ${tone === 'error' ? 'border-rose-200 bg-rose-50 text-rose-600' : 'border-slate-200 bg-slate-100 text-slate-400'}`}>
        <Icon className="h-7 w-7" aria-hidden />
      </div>
      <h2 className="text-base font-bold text-slate-900">{title}</h2>
      {description && <p className="mt-1 max-w-md text-sm text-slate-500">{description}</p>}
      {action && <div className="mt-5 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  );
}
