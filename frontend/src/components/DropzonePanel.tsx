import { useMemo } from "react";
import { useDropzone } from "react-dropzone";

import { useTasksStore } from "../store/useTasksStore";

function normalizePdfFilename(name: string): string {
  const lower = name.toLowerCase();
  const pdfIndex = lower.lastIndexOf(".pdf");
  if (pdfIndex === -1) return name.trim();
  return name.slice(0, pdfIndex + 4).trim();
}

function normalizeUploadFile(file: File): File {
  const normalizedName = normalizePdfFilename(file.name);
  if (normalizedName === file.name) return file;
  return new File([file], normalizedName, { type: file.type || "application/pdf", lastModified: file.lastModified });
}

export function DropzonePanel() {
  const uploadFiles = useTasksStore((state) => state.uploadFiles);
  const isUploading = useTasksStore((state) => state.isUploading);

  const dropzone = useDropzone({
    validator: (file) => {
      if (file.type === "application/pdf" || file.name.toLowerCase().includes(".pdf")) return null;
      return { code: "file-invalid-type", message: "Only PDF files are supported" };
    },
    multiple: true,
    onDrop: (acceptedFiles) => {
      void uploadFiles(acceptedFiles.map(normalizeUploadFile));
    }
  });

  const caption = useMemo(() => {
    if (isUploading) return "Отправка PDF-файлов...";
    if (dropzone.acceptedFiles.length > 0) return `Готовo к загрузке ${dropzone.acceptedFiles.length} PDF-файлов`;
    return "Перетащите PDF-файлы сюда";
  }, [dropzone.acceptedFiles.length, isUploading]);

  return (
    <div className="card">
      <div className="card-header">
        <p className="card-title">Загрузка документов</p>
        {isUploading && <div className="spinner" />}
      </div>

      <div className="card-body">
        <div
          {...dropzone.getRootProps()}
          className={`dropzone ${dropzone.isDragActive ? "active" : ""}`}
        >
          <input {...dropzone.getInputProps()} />
          <svg className="h-10 w-10 text-[#444]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
          </svg>
          <p className="text-sm text-[#666]">{caption}</p>
          <p className="text-xs text-[#444]">Поддерживаются PDF-файлы</p>
        </div>

        {dropzone.acceptedFiles.length > 0 && (
          <div className="mt-4 space-y-2">
            <p className="text-xs text-[#555]">Выбрано:</p>
            {dropzone.acceptedFiles.slice(0, 5).map((file) => (
              <div key={`${file.name}-${file.size}`} className="flex items-center gap-2 rounded-lg bg-[#1a1a1a] px-3 py-2 text-xs text-[#888]">
                <svg className="h-3.5 w-3.5 text-[#f97316]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                </svg>
                <span className="truncate">{file.name}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}