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
  const done = counts.DONE;
  const review = counts.REQUIRES_REVIEW;
  const failed = counts.FAILED;

  const progressPercent = total > 0 ? Math.round((done / total) * 100) : 0;

  return (
    <div className="card">
      <div className="card-header">
        <p className="card-title">Статистика</p>
        <span className="text-xs text-[#555]">{total} всего</span>
      </div>

      <div className="card-body space-y-5">
        {/* Stats grid */}
        <div className="grid grid-cols-3 gap-4">
          <div className="stat-card">
            <span className="stat-value">{done}</span>
            <span className="stat-label">Готово</span>
          </div>
          <div className="stat-card">
            <span className="stat-value text-[#f97316]">{review}</span>
            <span className="stat-label">На проверке</span>
          </div>
          <div className="stat-card">
            <span className="stat-value text-[#ef4444]">{failed}</span>
            <span className="stat-label">Ошибки</span>
          </div>
        </div>

        {/* Progress */}
        {total > 0 && (
          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs text-[#555]">
              <span>Прогресс</span>
              <span>{progressPercent}%</span>
            </div>
            <div className="progress-bar">
              <div className="progress-fill" style={{ width: `${progressPercent}%` }} />
            </div>
          </div>
        )}

        {/* Status breakdown */}
        <div className="space-y-1.5">
          {(["PENDING", "PROCESSING", "REQUIRES_REVIEW", "DONE", "FAILED"] as TaskStatus[]).map((status) => {
            const count = counts[status];
            if (count === 0) return null;
            return (
              <div key={status} className="flex items-center justify-between rounded-lg bg-[#161616] px-3 py-2">
                <span className="text-xs text-[#666]">{STATUS_LABELS[status]}</span>
                <span className="text-xs font-medium text-[#aaa]">{count}</span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}