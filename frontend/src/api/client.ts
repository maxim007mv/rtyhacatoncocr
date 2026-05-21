import axios from "axios";

import type { DocumentResult, DocumentTask, TasksResponse, ValidationErrors } from "../types";

const api = axios.create({
  baseURL: "/api/v1"
});

export async function uploadDocuments(files: File[]) {
  const formData = new FormData();
  files.forEach((file) => formData.append("files", file));

  const { data } = await api.post("/upload", formData, {
    headers: {
      "Content-Type": "multipart/form-data"
    }
  });

  return data;
}

export async function listTasks(): Promise<DocumentTask[]> {
  const { data } = await api.get<TasksResponse>("/tasks");
  return data.items ?? [];
}

export async function fetchTask(id: string): Promise<DocumentTask> {
  const { data } = await api.get<DocumentTask>(`/tasks/${id}`);
  return data;
}

export async function updateTask(
  id: string,
  payload: {
    status?: string;
    result_data: DocumentResult;
    validation_errors?: ValidationErrors;
  }
): Promise<DocumentTask> {
  const { data } = await api.put<DocumentTask>(`/tasks/${id}`, payload);
  return data;
}
