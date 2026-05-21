import { create } from "zustand";

import { fetchTask, listTasks, updateTask, uploadDocuments } from "../api/client";
import type { DocumentResult, DocumentTask, ValidationErrors } from "../types";

interface TasksState {
  tasks: DocumentTask[];
  selectedTaskId: string | null;
  isLoading: boolean;
  isUploading: boolean;
  error: string | null;
  pollerId: number | null;
  refreshTasks: () => Promise<void>;
  startPolling: () => Promise<void>;
  stopPolling: () => void;
  selectTask: (id: string) => Promise<void>;
  uploadFiles: (files: File[]) => Promise<void>;
  saveTask: (id: string, resultData: DocumentResult, validationErrors?: ValidationErrors) => Promise<void>;
}

function upsertTask(tasks: DocumentTask[], task: DocumentTask) {
  const next = tasks.filter((item) => item.id !== task.id);
  next.unshift(task);
  return next;
}

export const useTasksStore = create<TasksState>((set, get) => ({
  tasks: [],
  selectedTaskId: null,
  isLoading: false,
  isUploading: false,
  error: null,
  pollerId: null,

  refreshTasks: async () => {
    set({ isLoading: true, error: null });
    try {
      const tasks = await listTasks();
      set({ tasks, isLoading: false });
    } catch (error) {
      const message = error instanceof Error ? error.message : "Не удалось обновить список задач.";
      set({ error: message, isLoading: false });
    }
  },

  startPolling: async () => {
    await get().refreshTasks();
    get().stopPolling();
    const pollerId = window.setInterval(() => {
      void get().refreshTasks();
    }, 2000);
    set({ pollerId });
  },

  stopPolling: () => {
    const { pollerId } = get();
    if (pollerId !== null) {
      window.clearInterval(pollerId);
      set({ pollerId: null });
    }
  },

  selectTask: async (id: string) => {
    set({ selectedTaskId: id, error: null });
    try {
      const task = await fetchTask(id);
      set((state) => ({ tasks: upsertTask(state.tasks, task) }));
    } catch (error) {
      const message = error instanceof Error ? error.message : "Не удалось загрузить детали задачи.";
      set({ error: message });
    }
  },

  uploadFiles: async (files: File[]) => {
    if (files.length === 0) {
      return;
    }

    set({ isUploading: true, error: null });
    try {
      await uploadDocuments(files);
      await get().refreshTasks();
    } catch (error) {
      const message = error instanceof Error ? error.message : "Не удалось загрузить файлы.";
      set({ error: message });
    } finally {
      set({ isUploading: false });
    }
  },

  saveTask: async (id: string, resultData: DocumentResult, validationErrors?: ValidationErrors) => {
    set({ error: null });
    try {
      const updated = await updateTask(id, {
        status: "DONE",
        result_data: resultData,
        validation_errors: validationErrors
      });
      set((state) => ({ tasks: upsertTask(state.tasks, updated) }));
    } catch (error) {
      const message = error instanceof Error ? error.message : "Не удалось сохранить изменения.";
      set({ error: message });
    }
  }
}));
