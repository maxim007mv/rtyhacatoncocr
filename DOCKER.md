# Docker Run

## What starts
- `ollama` - isolated model runtime
- `ollama-init` - one-shot alias bootstrap for `qwen2-doc` and `qwen2-doc-text`
- `app` - FastAPI web UI and processing backend

## One command
```powershell
docker compose up --build -d
```

Then open:
```text
http://127.0.0.1:8000
```

## Stop
```powershell
docker compose down
```

## Reset Ollama container data
```powershell
docker compose down -v
```

## Notes
- For GPU inference in Docker Desktop, NVIDIA GPU support must be enabled.
- The dataset is mounted read-only from `./dataset`.
- Results and caches are written to `./storage`.
- On first start, `ollama-init` may need time to pull base models and create aliases.
