import { useMemo } from "react";
import { useDropzone } from "react-dropzone";

import { useTasksStore } from "../store/useTasksStore";

function normalizePdfFilename(name: string): string {
  const lower = name.toLowerCase();
  const pdfIndex = lower.lastIndexOf(".pdf");
  if (pdfIndex === -1) {
    return name.trim();
  }
  return name.slice(0, pdfIndex + 4).trim();
}

function isPdfLikeFile(file: File): boolean {
  return file.type === "application/pdf" || file.name.toLowerCase().includes(".pdf");
}

function normalizeUploadFile(file: File): File {
  const normalizedName = normalizePdfFilename(file.name);
  if (normalizedName === file.name) {
    return file;
  }

  return new File([file], normalizedName, {
    type: file.type || "application/pdf",
    lastModified: file.lastModified
  });
}

export function DropzonePanel() {
  const uploadFiles = useTasksStore((state) => state.uploadFiles);
  const isUploading = useTasksStore((state) => state.isUploading);

  const dropzone = useDropzone({
    validator: (file) => {
      if (isPdfLikeFile(file)) {
        return null;
      }

      return {
        code: "file-invalid-type",
        message: "Only PDF files are supported."
      };
    },
    multiple: true,
    onDrop: (acceptedFiles) => {
      void uploadFiles(acceptedFiles.map(normalizeUploadFile));
    }
  });

  const caption = useMemo(() => {
    if (isUploading) {
      return "Отправка PDF-файлов...";
    }
    if (dropzone.acceptedFiles.length > 0) {
      return `Готовo к загрузке ${dropzone.acceptedFiles.length} PDF-файлов`;
    }
    return "Перетащите сюда PDF-файлы для обработки";
  }, [dropzone.acceptedFiles.length, isUploading]);

  return (
    <section className="panel">
      <div className="flex items-center justify-between">
        <div>
          <p className="label">Загрузка</p>
          <h2 className="title">PDF Файлы</h2>
        </div>
        {isUploading ? (
          <div className="flex items-center gap-2 text-[#f97316]">
            <div className="spinner" />
            <span className="text-sm">Отправка...</span>
          </div>
        ) : (
          <span className="badge border-[#f97316]/30 bg-[#f97316]/10 text-[#f97316]">
            Готовo
          </span>
        )}
      </div>

      <div
        {...dropzone.getRootProps()}
        className={`mt-4 cursor-pointer rounded-2xl border-2 border-dashed border-[#3a3a3a] bg-[#242424] p-8 text-center transition-all duration-200 ${
          dropzone.isDragActive
            ? "border-[#f97316] bg-[#f97316]/10 scale-[1.02]"
            : "hover:border-[#4a4a4a] hover:bg-[#2e2e2e]"
        }`}
      >
        <input {...dropzone.getInputProps()} />

        <div className="mb-3 flex justify-center">
          <svg
            className="h-12 w-12 text-[#666666] transition-colors group-hover:text-[#f97316]"
            fill="none"
            viewBox="0 0 24 24"
            stroke="currentColor"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={1.5}
              d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12"
            />
          </svg>
        </div>

        <p className="title text-lg text-[#f5f5f5]">Перетащите PDF-файлы</p>
        <p className="mt-2 max-w-sm text-sm text-[#a0a0a0]">{caption}</p>
      </div>

      {dropzone.acceptedFiles.length > 0 && (
        <div className="mt-4 space-y-2">
          <p className="label">Выбрано файлов ({dropzone.acceptedFiles.length})</p>
          <ul className="space-y-1.5">
            {dropzone.acceptedFiles.slice(0, 6).map((file) => (
              <li
                key={`${file.name}-${file.size}`}
                className="flex items-center gap-2 rounded-lg bg-[#242424] px-3 py-2 text-sm text-[#a0a0a0]"
              >
                <svg className="h-4 w-4 text-[#f97316]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                </svg>
                <span className="truncate">{file.name}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}