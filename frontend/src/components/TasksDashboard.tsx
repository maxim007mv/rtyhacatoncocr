import type { DocumentTask, TaskStatus } from "../types";

const STATUS_MAP: Record<TaskStatus, { label: string; cls: string }> = {
  PENDING: { label: "Ожидает", cls: "badge-pending" },
  PROCESSING: { label: "В работе", cls: "badge-processing" },
  REQUIRES_REVIEW: { label: "На проверке", cls: "badge-review" },
  DONE: { label: "Готово", cls: "badge-done" },
  FAILED: { label: "Ошибка", cls: "badge-failed" }
};

export function TasksDashboard(props: {
  tasks: DocumentTask[];
  selectedTaskId: string | null;
  onSelect: (id: string) => void;
}) {
  const { tasks, selectedTaskId, onSelect } = props;

  return (
    <div>
      <div className="card">
        <div className="card-header">
          <p className="card-title">Документы ({tasks.length})</p>
        </div>

        {tasks.length === 0 ? (
          <div className="empty-state">
            <svg className="empty-state-icon" width="40" height="40" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
            </svg>
            <p className="empty-state-text">Нет загруженных документов</p>
          </div>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>Файл</th>
                <th>Статус</th>
                <th>Обновлено</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {tasks.map((task) => (
                <tr
                  key={task.id}
                  className={selectedTaskId === task.id ? "selected" : ""}
                  onClick={() => onSelect(task.id)}
                >
                  <td>
                    <span className="font-medium">{task.original_filename}</span>
                  </td>
                  <td>
                    <span className={`badge ${STATUS_MAP[task.status].cls}`}>
                      {STATUS_MAP[task.status].label}
                    </span>
                  </td>
                  <td className="text-[#555]">
                    {new Date(task.updated_at).toLocaleString("ru-RU")}
                  </td>
                  <td>
                    <button
                      className="btn btn-ghost btn-sm"
                      onClick={(e) => { e.stopPropagation(); onSelect(task.id); }}
                    >
                      Открыть
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}