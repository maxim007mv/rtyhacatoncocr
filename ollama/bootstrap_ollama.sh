#!/bin/sh
set -eu

export OLLAMA_HOST="${OLLAMA_HOST:-http://ollama:11434}"

echo "Waiting for Ollama at ${OLLAMA_HOST}..."
until ollama list >/dev/null 2>&1; do
  sleep 2
done

ensure_model() {
  model_name="$1"
  modelfile_path="$2"

  if ollama list | awk '{print $1}' | grep -qx "${model_name}:latest"; then
    echo "Model alias ${model_name}:latest already exists."
    return 0
  fi

  echo "Creating model alias ${model_name} from ${modelfile_path}..."
  ollama create "${model_name}" -f "${modelfile_path}"
}

ensure_model "qwen2-doc" "/bootstrap/Modelfile.qwen2-doc"
ensure_model "qwen2-doc-text" "/bootstrap/Modelfile.qwen2-doc-text"

echo "Ollama bootstrap complete."
