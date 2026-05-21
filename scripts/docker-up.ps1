$ErrorActionPreference = "Stop"

Write-Host "Starting Docker stack..."
docker compose up --build -d

Write-Host "Stack started."
Write-Host "App:    http://127.0.0.1:8000"
Write-Host "Ollama: http://127.0.0.1:11434"
