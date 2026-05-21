import { useEffect } from "react";

import { DropzonePanel } from "./components/DropzonePanel";
import { StatusOverview } from "./components/StatusOverview";
import { TasksDashboard } from "./components/TasksDashboard";
import { VerificationSplit } from "./components/VerificationSplit";
import { useTasksStore } from "./store/useTasksStore";

export default function App() {
  const tasks = useTasksStore((state) => state.tasks);
  const selectedTaskId = useTasksStore((state) => state.selectedTaskId);
  const startPolling = useTasksStore((state) => state.startPolling);
  const stopPolling = useTasksStore((state) => state.stopPolling);
  const selectTask = useTasksStore((state) => state.selectTask);
  const error = useTasksStore((state) => state.error);

  useEffect(() => {
    void startPolling();
    return () => stopPolling();
  }, [startPolling, stopPolling]);

  const selectedTask = tasks.find((task) => task.id === selectedTaskId);

  return (
    <div className="min-h-screen bg-[#0f0f0f] text-[#f5f5f5]">
      {/* Ambient background glows */}
      <div className="pointer-events-none fixed inset-0 z-0 overflow-hidden">
        <div className="absolute -left-40 top-40 h-[400px] w-[400px] rounded-full bg-[#f97316]/5 blur-[100px]" />
        <div className="absolute -right-40 top-80 h-[300px] w-[300px] rounded-full bg-[#3b82f6]/5 blur-[100px]" />
        <div className="absolute left-1/3 top-1/2 h-[250px] w-[250px] rounded-full bg-[#22c55e]/5 blur-[80px]" />
      </div>

      <main className="relative z-10 mx-auto max-w-[1600px] px-4 py-6 sm:px-6 lg:px-8">
        {/* Header */}
        <header className="mb-6 overflow-hidden rounded-2xl border border-[#3a3a3a] bg-[#1a1a1a] p-6 shadow-card">
          <div className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
            <div>
              <p className="label mb-1">OCR Service</p>
              <h1 className="title-lg">Центр обработки первички</h1>
              <p className="mt-3 max-w-2xl text-sm text-[#a0a0a0]">
                Загрузка PDF-файлов, автоматическое распознавание данных через ML и ручная верификация результата.
              </p>
            </div>

            {/* Tech badges */}
            <div className="grid gap-3 sm:grid-cols-4">
              <div className="rounded-xl border border-[#3a3a3a] bg-[#242424] px-4 py-3">
                <p className="label">API</p>
                <p className="mt-1 font-mono text-sm text-[#f5f5f5]">Go + Fiber</p>
              </div>
              <div className="rounded-xl border border-[#3a3a3a] bg-[#242424] px-4 py-3">
                <p className="label">Worker</p>
                <p className="mt-1 font-mono text-sm text-[#f97316]">Celery + Ollama</p>
              </div>
              <div className="rounded-xl border border-[#3a3a3a] bg-[#242424] px-4 py-3">
                <p className="label">Storage</p>
                <p className="mt-1 font-mono text-sm text-[#f5f5f5]">MinIO</p>
              </div>
              <div className="rounded-xl border border-[#3a3a3a] bg-[#242424] px-4 py-3">
                <p className="label">Database</p>
                <p className="mt-1 font-mono text-sm text-[#f5f5f5]">PostgreSQL</p>
              </div>
            </div>
          </div>
        </header>

        {/* Error banner */}
        {error ? (
          <div className="mb-5 flex items-center gap-3 rounded-xl border border-[#ef4444]/30 bg-[#ef4444]/10 px-5 py-4 text-sm text-[#ef4444]">
            <svg className="h-5 w-5 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
            {error}
          </div>
        ) : null}

        {/* Main grid */}
        <div className="grid gap-5 xl:grid-cols-[360px,minmax(0,1fr)]">
          {/* Left sidebar */}
          <div className="space-y-5">
            <DropzonePanel />
            <StatusOverview tasks={tasks} />
          </div>

          {/* Main content */}
          <div className="space-y-5">
            <TasksDashboard
              tasks={tasks}
              selectedTaskId={selectedTaskId}
              onSelect={(id) => void selectTask(id)}
            />
            <VerificationSplit task={selectedTask} />
          </div>
        </div>
      </main>
    </div>
  );
}