import type { DocumentTask, TaskStatus } from "../types";

const STATUS_CONFIG: Record<TaskStatus, { label: string; color: string; bg: string }> = {
  PENDING: { label: "Ожидает", color: "text-[#f59e0b]", bg: "bg-[#f59e0b]/10 border-[#f59e0b]/30" },
  PROCESSING: { label: "В работе", color: "text-[#3b82f6]", bg: "bg-[#3b82f6]/10 border-[#3b82f6]/30" },
  REQUIRES_REVIEW: { label: "Проверка", color: "text-[#eab308]", bg: "bg-[#eab308]/10 border-[#eab308]/30" },
  DONE: { label: "Готово", color: "text-[#22c55e]", bg: "bg-[#22c55e]/10 border-[#22c55e]/30" },
  FAILED: { label: "Ошибка", color: "text-[#ef4444]", bg: "bg-[#ef4444]/10 border-[#ef4444]/30" }
};

const STATUS_ICONS: Record<TaskStatus, string> = {
  PENDING: "○",
  PROCESSING: "◐",
  REQUIRES_REVIEW: "◑",
  DONE: "●",
  FAILED: "✕"
};

export function TasksDashboard(props: {
  tasks: DocumentTask[];
  selectedTaskId: string | null;
  onSelect: (id: string) => void;
}) {
  const { tasks, selectedTaskId, onSelect } = props;

  return (
    <section className="panel">
      <div className="flex items-center justify-between">
        <div>
          <p className="label">Документы</p>
          <h2 className="title">Все задачи</h2>
        </div>
        <p className="text-xs text-[#666666]">Обновляется каждые 2 сек</p>
      </div>

      <div className="mt-4 overflow-hidden rounded-xl border border-[#3a3a3a]">
        <table className="table">
          <thead>
            <tr>
              <th>Файл</th>
              <th>Статус</th>
              <th>Обновлено</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {tasks.length === 0 ? (
              <tr>
                <td colSpan={4} className="py-12 text-center text-[#666666]">
                  <div className="flex flex-col items-center gap-2">
                    <svg className="h-8 w-8 text-[#3a3a3a]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                    </svg>
                    <p>Пока нет загруженных документов</p>
                  </div>
                </td>
              </tr>
            ) : (
              tasks.map((task) => (
                <tr
                  key={task.id}
                  className={selectedTaskId === task.id ? "bg-[#f97316]/10" : "hover:bg-[#2e2e2e] cursor-pointer"}
                  onClick={() => onSelect(task.id)}
                >
                  <td>
                    <div className="flex items-center gap-2">
                      <svg className="h-4 w-4 flex-shrink-0 text-[#f97316]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                      </svg>
                      <span className="truncate font-medium text-[#f5f5f5]" title={task.original_filename}>
                        {task.original_filename}
                      </span>
                    </div>
                  </td>
                  <td>
                    <span className={`badge ${STATUS_CONFIG[task.status].bg} ${STATUS_CONFIG[task.status].color}`}>
                      <span>{STATUS_ICONS[task.status]}</span>
                      {STATUS_CONFIG[task.status].label}
                    </span>
                  </td>
                  <td className="text-[#666666]">
                    {new Date(task.updated_at).toLocaleString("ru-RU")}
                  </td>
                  <td>
                    <button
                      className="btn btn-ghost text-xs"
                      onClick={(e) => { e.stopPropagation(); onSelect(task.id); }}
                    >
                      Открыть
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}