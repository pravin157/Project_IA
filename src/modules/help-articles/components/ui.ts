// Class names matching the existing dashboard (Sales/Coupons pages).

export const pageClass = 'min-h-full w-full bg-slate-50 px-4 py-6 sm:px-6 sm:py-8 lg:px-10 lg:py-10 text-slate-800';
export const containerClass = 'mx-auto w-full max-w-6xl';
export const cardClass = 'rounded-2xl border border-slate-200/90 bg-white shadow-sm';
export const focusRing = 'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1976D2]/40 focus-visible:ring-offset-2';

export const buttonPrimary =
  `inline-flex items-center justify-center gap-2 rounded-xl bg-[#1976D2] px-4 py-2.5 text-sm font-bold text-white shadow-md shadow-[#1976D2]/20 transition-colors hover:bg-[#1565C0] disabled:cursor-not-allowed disabled:bg-slate-300 disabled:shadow-none ${focusRing}`;

export const buttonSecondary =
  `inline-flex items-center justify-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 shadow-sm transition-colors hover:bg-slate-100 hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-50 ${focusRing}`;

export const buttonSmall =
  `inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-100 hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-50 ${focusRing}`;

export const inputClass =
  'w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 shadow-sm outline-none transition-all placeholder:text-slate-400 focus:border-[#1976D2] focus:ring-2 focus:ring-[#1976D2]/20';
