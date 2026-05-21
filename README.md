# OCR Platform

Монорепозиторий для OCR-сервиса обработки бухгалтерских документов: загрузка PDF, асинхронный ML pipeline и ручная верификация результата.

## Состав

- `api-gateway/` - Go + Fiber. Принимает multipart PDF, пишет задачу в PostgreSQL, кладет файл в MinIO и публикует Celery-совместимое сообщение в RabbitMQ.
- `ml-worker/` - Python + Celery. Забирает задачу, читает PDF из MinIO, прогоняет OCR/LLM/валидацию и сохраняет `result_data` в PostgreSQL.
- `frontend/` - React + Vite + Zustand + Tailwind. Пакетная загрузка, дашборд статусов и split-screen верификация.
- `infrastructure/` - SQL-инициализация PostgreSQL с `pgvector` и bootstrap для MinIO.

## Быстрый старт

1. Запустите инфраструктуру и сервисы:

```bash
docker compose up --build
```

2. Откройте:

- Frontend: `http://localhost:15173`
- API Gateway: `http://localhost:18080`
- MinIO API: `http://localhost:19000`
- MinIO Console: `http://localhost:19001`
- RabbitMQ broker: `localhost:5673`
- RabbitMQ UI: `http://localhost:15673`
- PostgreSQL: `localhost:15434`
- Redis: `localhost:16380`
- Ollama API: `http://localhost:11434` (external shared Ollama endpoint)

## Переменные и режимы

Корневой `.env` уже содержит дефолтные значения для локального запуска.

По умолчанию включен реальный inference-контур:

- `OCR_DISABLE_REAL_MODEL=false`
- `LLM_MOCK=false`
- `ENABLE_SEMANTIC_MATCHING=true`

Во время старта стек:

- тянет `qwen2.5:7b-instruct` в внешний Ollama по `OLLAMA_BASE_URL`
- прогревает PaddleOCR и скачивает его веса
- скачивает модель `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`

## API

- `POST /api/v1/upload` - пакетная загрузка PDF через `multipart/form-data`, поле `files`
- `GET /api/v1/tasks` - список задач
- `GET /api/v1/tasks/:id` - детали задачи
- `PUT /api/v1/tasks/:id` - сохранение исправленного JSON
- `GET /api/v1/tasks/:id/file` - исходный PDF из MinIO

## Что проверено

- `api-gateway`: `go mod tidy` и `go build ./...`
- `ml-worker`: `python -m compileall ml-worker`
- `frontend`: `npm install` и `npm run build`

## Ограничения текущего каркаса

- `codex.yaml` добавлен как рабочий placeholder под локальный proxy `/api`; точный schema может зависеть от версии локального Codex.
- По умолчанию стек использует внешний Ollama endpoint `http://host.docker.internal:11434`. В текущем окружении это рабочий shared Ollama runtime.
- В `docker-compose.yml` оставлен опциональный профиль `local-ollama`, но по умолчанию он не нужен.
- Semantic matching включен, но качество совпадений зависит от наполнения таблицы `nomenclature_dict`.
