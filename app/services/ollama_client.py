from __future__ import annotations

import json
from typing import Any

import httpx

from app.config import Settings
from app.schemas import ModelHealth


class OllamaError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client = httpx.AsyncClient(base_url=settings.ollama_base_url, timeout=20.0)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def health(self) -> ModelHealth:
        diagnostics: list[str] = []
        available_models: list[str] = []
        required_models = {
            self.settings.vision_model: False,
            self.settings.text_model: False,
        }

        try:
            response = await self._client.get("/api/tags")
            response.raise_for_status()
            payload = response.json()
            available_models = [item.get("name", "") for item in payload.get("models", [])]
            for model_name in required_models:
                required_models[model_name] = any(
                    available == model_name or available.startswith(f"{model_name}:")
                    for available in available_models
                )
            if not available_models:
                diagnostics.append("Ollama доступен, но список моделей пуст.")
        except Exception as exc:
            diagnostics.append(f"Ollama недоступен: {exc}")
            return ModelHealth(
                ollama_reachable=False,
                base_url=self.settings.ollama_base_url,
                available_models=[],
                required_models=required_models,
                diagnostics=diagnostics,
            )

        for model_name, ready in required_models.items():
            if not ready:
                diagnostics.append(
                    f"Не найдена модель '{model_name}'. Создайте alias через файлы из папки ollama/."
                )

        return ModelHealth(
            ollama_reachable=True,
            base_url=self.settings.ollama_base_url,
            available_models=available_models,
            required_models=required_models,
            diagnostics=diagnostics,
        )

    async def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        options: dict[str, Any] | None = None,
        format_schema: dict[str, Any] | str | None = None,
        keep_alive: str | int | None = None,
        timeout_sec: int | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {
                "num_ctx": self.settings.num_ctx,
                **(options or {}),
            },
        }
        if format_schema is not None:
            payload["format"] = format_schema
        if keep_alive is not None:
            payload["keep_alive"] = keep_alive

        try:
            response = await self._client.post(
                "/api/chat",
                json=payload,
                timeout=timeout_sec or self.settings.text_timeout_sec,
            )
        except httpx.HTTPError as exc:
            raise OllamaError(f"Ошибка обращения к Ollama: {exc}") from exc

        if response.status_code >= 400:
            detail = response.text.strip()
            try:
                detail_json = response.json()
                detail = json.dumps(detail_json, ensure_ascii=False)
            except ValueError:
                pass
            raise OllamaError(
                f"Ollama вернул {response.status_code}. "
                f"Проверьте num_ctx, OLLAMA_NUM_PARALLEL=1 и объём VRAM. Детали: {detail}"
            )

        payload = response.json()
        message = payload.get("message") or {}
        if "content" not in message:
            raise OllamaError(f"Ollama вернул неожиданный ответ: {payload}")
        return payload

    async def warm_model(self, model: str, keep_alive: str | int | None = None) -> None:
        try:
            response = await self._client.post(
                "/api/generate",
                json={
                    "model": model,
                    "prompt": "",
                    "stream": False,
                    "keep_alive": keep_alive or self.settings.ollama_keep_alive_busy,
                    "options": {"num_ctx": self.settings.num_ctx},
                },
                timeout=30,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise OllamaError(f"Не удалось прогреть модель {model}: {exc}") from exc

    async def unload_model(self, model: str) -> None:
        try:
            response = await self._client.post(
                "/api/generate",
                json={
                    "model": model,
                    "prompt": "",
                    "stream": False,
                    "keep_alive": self.settings.ollama_keep_alive_idle,
                    "options": {"num_ctx": self.settings.num_ctx},
                },
                timeout=30,
            )
            response.raise_for_status()
        except (OllamaError, httpx.HTTPError):
            return
