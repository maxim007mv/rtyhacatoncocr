Write-Host "Creating qwen2-doc alias..."
ollama create qwen2-doc -f .\ollama\Modelfile.qwen2-doc

Write-Host "Creating qwen2-doc-text alias..."
ollama create qwen2-doc-text -f .\ollama\Modelfile.qwen2-doc-text
