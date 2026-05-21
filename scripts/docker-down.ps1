$ErrorActionPreference = "Stop"

Write-Host "Stopping Docker stack..."
docker compose down

Write-Host "Stack stopped."
