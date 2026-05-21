import { useEffect, useState } from "react";

import { DropzonePanel } from "./components/DropzonePanel";
import { StatusOverview } from "./components/StatusOverview";
import { TasksDashboard } from "./components/TasksDashboard";
import { VerificationSplit } from "./components/VerificationSplit";
import { useTasksStore } from "./store/useTasksStore";

type View = "tasks" | "upload" | "verify";

function Sidebar({
  currentView,
  onViewChange
}: {
  currentView: View;
  onViewChange: (v: View) => void;
}) {
  const tasks = useTasksStore((s) => s.tasks);
  const doneCount = tasks.filter((t) => t.status === "DONE").length;
  const reviewCount = tasks.filter((t) => t.status === "REQUIRES_REVIEW").length;
  const failedCount = tasks.filter((t) => t.status === "FAILED").length;

  return (
    <div className="sidebar">
      {/* Logo / Header */}
      <div className="sidebar-header">
        <div className="flex items-center gap-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#f97316]">
            <svg className="h-5 w-5 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
            </svg>
          </div>
          <div>
            <p className="text-sm font-semibold text-[#e5e5e5]">OCR Platform</p>
            <p className="text-xs text-[#555]">Документы</p>
          </div>
        </div>
      </div>

      {/* Navigation */}
      <nav className="sidebar-nav">
        <button
          className={`nav-item w-full ${currentView === "tasks" ? "active" : ""}`}
          onClick={() => onViewChange("tasks")}
        >
          <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2m-3 7h3m-3 4h3m-6-4h.01M9 16h.01" />
          </svg>
          Все задачи
          <span className="ml-auto text-xs text-[#555]">{tasks.length}</span>
        </button>

        <button
          className={`nav-item w-full ${currentView === "upload" ? "active" : ""}`}
          onClick={() => onViewChange("upload")}
        >
          <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
          </svg>
          Загрузить
        </button>

        <button
          className={`nav-item w-full ${currentView === "verify" ? "active" : ""}`}
          onClick={() => onViewChange("verify")}
        >
          <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
          Верификация
          {reviewCount > 0 && (
            <span className="ml-auto rounded-full bg-[#f97316] px-2 py-0.5 text-xs text-white">{reviewCount}</span>
          )}
        </button>
      </nav>

      {/* Stats at bottom */}
      <div className="border-t border-[#222] p-4 space-y-3">
        <div className="flex items-center justify-between text-xs">
          <span className="text-[#555]">Готово</span>
          <span className="text-[#22c55e]">{doneCount}</span>
        </div>
        <div className="flex items-center justify-between text-xs">
          <span className="text-[#555]">На проверке</span>
          <span className="text-[#eab308]">{reviewCount}</span>
        </div>
        <div className="flex items-center justify-between text-xs">
          <span className="text-[#555]">Ошибки</span>
          <span className="text-[#ef4444]">{failedCount}</span>
        </div>
      </div>
    </div>
  );
}

function TopBar({ title, error }: { title: string; error: string | null }) {
  return (
    <div className="topbar">
      <h1 className="topbar-title">{title}</h1>
      <div className="flex items-center gap-3">
        {error && (
          <div className="flex items-center gap-2 rounded-lg bg-[#ef4444]/10 px-3 py-1.5 text-xs text-[#ef4444]">
            <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
            {error}
          </div>
        )}
        <div className="h-4 w-4 rounded-full bg-[#22c55e]" title="Система работает" />
      </div>
    </div>
  );
}

const VIEW_TITLES: Record<View, string> = {
  tasks: "Все задачи",
  upload: "Загрузка документов",
  verify: "Верификация"
};

export default function App() {
  const tasks = useTasksStore((state) => state.tasks);
  const selectedTaskId = useTasksStore((state) => state.selectedTaskId);
  const startPolling = useTasksStore((state) => state.startPolling);
  const stopPolling = useTasksStore((state) => state.stopPolling);
  const selectTask = useTasksStore((state) => state.selectTask);
  const error = useTasksStore((state) => state.error);

  const [view, setView] = useState<View>("tasks");

  useEffect(() => {
    void startPolling();
    return () => stopPolling();
  }, [startPolling, stopPolling]);

  const selectedTask = tasks.find((t) => t.id === selectedTaskId);

  // Auto-switch to verify when task selected
  useEffect(() => {
    if (selectedTaskId && view === "tasks") {
      setView("verify");
    }
  }, [selectedTaskId]);

  return (
    <div className="app-layout">
      <Sidebar currentView={view} onViewChange={setView} />

      <div className="main-content">
        <TopBar title={VIEW_TITLES[view]} error={error} />

        <div className="content-area">
          {view === "tasks" && (
            <TasksDashboard
              tasks={tasks}
              selectedTaskId={selectedTaskId}
              onSelect={(id) => { selectTask(id); setView("verify"); }}
            />
          )}

          {view === "upload" && (
            <div className="space-y-6">
              <DropzonePanel />
              <StatusOverview tasks={tasks} />
            </div>
          )}

          {view === "verify" && (
            <VerificationSplit task={selectedTask} />
          )}
        </div>
      </div>
    </div>
  );
}