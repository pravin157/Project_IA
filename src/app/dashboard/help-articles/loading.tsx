export default function Loading() {
  return (
    <div className="min-h-full w-full bg-slate-50 px-4 py-6 sm:px-6 sm:py-8 lg:px-10 lg:py-10" role="status" aria-label="Loading help articles">
      <div className="mx-auto w-full max-w-6xl animate-pulse motion-reduce:animate-none">
        <div className="h-8 w-56 rounded-lg bg-slate-200" />
        <div className="mt-3 h-4 w-80 max-w-full rounded bg-slate-200" />
        <div className="mt-6 h-14 rounded-2xl border border-slate-200/90 bg-white" />
        <div className="mt-6 grid gap-6 lg:grid-cols-[250px_minmax(0,1fr)]">
          <div className="hidden h-96 rounded-2xl border border-slate-200/90 bg-white lg:block" />
          <div className="space-y-3">
            <div className="h-28 rounded-2xl border border-slate-200/90 bg-white" />
            <div className="h-28 rounded-2xl border border-slate-200/90 bg-white" />
            <div className="h-28 rounded-2xl border border-slate-200/90 bg-white" />
          </div>
        </div>
      </div>
    </div>
  );
}
