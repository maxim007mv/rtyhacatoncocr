import type { DocumentTask, TaskStatus } from "../types";

const STATUS_LABELS: Record<TaskStatus, string> = {
  PENDING: "Ожидает",
  PROCESSING: "В работе",
  REQUIRES_REVIEW: "На проверке",
  DONE: "Готово",
  FAILED: "Ошибка"
};

export function StatusOverview({ tasks }: { tasks: DocumentTask[] }) {
  const counts = tasks.reduce<Record<TaskStatus, number>>(
    (acc, task) => {
      acc[task.status] += 1;
      return acc;
    },
    {
      PENDING: 0,
      PROCESSING: 0,
      REQUIRES_REVIEW: 0,
      DONE: 0,
      FAILED: 0
    }
  );

  const total = tasks.length;
  const processing = counts.PROCESSING;
  const review = counts.REQUIRES_REVIEW;
  const done = counts.DONE;
  const failed = counts.FAILED;

  // Progress calculation
  const completedPercent = total > 0 ? Math.round((done / total) * 100) : 0;
  const hasErrors = failed > 0;

  return (
    <section className="panel">
      <div className="mb-4">
        <p className="label">Pipeline</p>
        <h2 className="title">Обработка</h2>
      </div>

      {/* Main stats */}
      <div className="grid grid-cols-3 gap-4">
        {/* Completed */}
        <div className="rounded-xl border border-[#3a3a3a] bg-[#242424] p-4">
          <div className="flex items-center gap-2">
            <div className="flex h-6 w-6 items-center justify-center rounded-md bg-[#22c55e]/10">
              <svg className="h-3.5 w-3.5 text-[#22c55e]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
              </svg>
            </div>
            <span className="text-xs text-[#666666]">Готово</span>
          </div>
          <p className="mt-2 text-2xl font-semibold text-[#f5f5f5]">{done}</p>
        </div>

        {/* In progress */}
        <div className="rounded-xl border border-[#3a3a3a] bg-[#242424] p-4">
          <div className="flex items-center gap-2">
            <div className="flex h-6 w-6 items-center justify-center rounded-md bg-[#f97316]/10">
              <svg className="h-3.5 w-3.5 animate-spin text-[#f97316]" fill="none" viewBox="0 0 24 24">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
              </svg>
            </div>
            <span className="text-xs text-[#666666]">В процессе</span>
          </div>
          <p className="mt-2 text-2xl font-semibold text-[#f5f5f5]">{processing + review}</p>
        </div>

        {/* Errors */}
        <div className="rounded-xl border border-[#3a3a3a] bg-[#242424] p-4">
          <div className="flex items-center gap-2">
            <div className={`flex h-6 w-6 items-center justify-center rounded-md ${hasErrors ? "bg-[#ef4444]/10" : "bg-[#3a3a3a]"}`}>
              <svg className={`h-3.5 w-3.5 ${hasErrors ? "text-[#ef4444]" : "text-[#666666]"}`} fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
              </svg>
            </div>
            <span className="text-xs text-[#666666]">Ошибки</span>
          </div>
          <p className={`mt-2 text-2xl font-semibold ${hasErrors ? "text-[#ef4444]" : "text-[#666666]"}`}>{failed}</p>
        </div>
      </div>

      {/* Progress bar */}
      <div className="mt-5">
        <div className="flex items-center justify-between text-xs text-[#666666]">
          <span>Прогресс</span>
          <span>{completedPercent}%</span>
        </div>
        <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-[#3a3a3a]">
          <div
            className={`h-full rounded-full transition-all duration-500 ${hasErrors ? "bg-[#f97316]" : "bg-[#f97316]"}`}
            style={{ width: `${completedPercent}%` }}
          />
        </div>
        <div className="mt-3 flex items-center justify-between text-xs text-[#666666]">
          <span>{done} обработано</span>
          <span>{counts.PENDING + processing + review} в очереди</span>
        </div>
      </div>

      {/* Status breakdown - minimal list */}
      <div className="mt-5 space-y-2">
        <p className="label">Детализация</p>
        <div className="space-y-1">
          {(Object.keys(STATUS_LABELS) as TaskStatus[]).map((status) => {
            const count = counts[status];
            if (count === 0) return null;

            return (
              <div
                key={status}
                className="flex items-center justify-between rounded-lg bg-[#242424] px-3 py-2"
              >
                <span className="text-sm text-[#a0a0a0]">{STATUS_LABELS[status]}</span>
                <span className="text-sm font-medium text-[#f5f5f5]">{count}</span>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}