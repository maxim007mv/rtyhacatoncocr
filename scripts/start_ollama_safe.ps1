$env:OLLAMA_NUM_PARALLEL = "1"
$env:OLLAMA_MAX_LOADED_MODELS = "1"
$env:OLLAMA_MAX_QUEUE = "32"

# Optional memory knobs. Enable only if you still see VRAM pressure.
# $env:OLLAMA_FLASH_ATTENTION = "1"
# $env:OLLAMA_KV_CACHE_TYPE = "q8_0"

Write-Host "Starting Ollama with safe memory defaults..."
Write-Host "OLLAMA_NUM_PARALLEL=$env:OLLAMA_NUM_PARALLEL"
Write-Host "OLLAMA_MAX_LOADED_MODELS=$env:OLLAMA_MAX_LOADED_MODELS"
Write-Host "OLLAMA_MAX_QUEUE=$env:OLLAMA_MAX_QUEUE"

ollama serve
