from __future__ import annotations

import base64
import json
import os
import re
import unicodedata
from itertools import product
from typing import Any

import requests


SYSTEM_PROMPT = """
Ты извлекаешь структурированные данные из бухгалтерских документов РФ.
Верни ровно один JSON-объект по схеме.
Не переводи текст и не меняй алфавит: кириллица должна оставаться кириллицей.
Не придумывай отсутствующие поля.
Рубли всегда нормализуй в код RUB.
Даты всегда возвращай в формате YYYY-MM-DD.
""".strip()

EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "document_type": {"type": "string"},
        "invoice_number": {"type": ["string", "null"]},
        "invoice_date": {"type": ["string", "null"]},
        "contract_number": {"type": ["string", "null"]},
        "contract_date": {"type": ["string", "null"]},
        "supplier_name": {"type": ["string", "null"]},
        "supplier_inn": {"type": ["string", "null"]},
        "supplier_kpp": {"type": ["string", "null"]},
        "supplier_account": {"type": ["string", "null"]},
        "supplier_address": {"type": ["string", "null"]},
        "supplier_bank": {"type": ["string", "null"]},
        "supplier_bik": {"type": ["string", "null"]},
        "buyer_name": {"type": ["string", "null"]},
        "buyer_inn": {"type": ["string", "null"]},
        "buyer_kpp": {"type": ["string", "null"]},
        "buyer_account": {"type": ["string", "null"]},
        "buyer_address": {"type": ["string", "null"]},
        "buyer_bank": {"type": ["string", "null"]},
        "buyer_bik": {"type": ["string", "null"]},
        "signer_name": {"type": ["string", "null"]},
        "signer_position": {"type": ["string", "null"]},
        "signer_basis": {"type": ["string", "null"]},
        "currency": {"type": "string"},
        "subtotal": {"type": ["number", "null"]},
        "tax": {"type": ["number", "null"]},
        "tax_rate": {"type": ["number", "null"]},
        "total": {"type": ["number", "null"]},
        "line_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string"},
                    "quantity": {"type": ["number", "null"]},
                    "unit": {"type": ["string", "null"]},
                    "unit_price": {"type": ["number", "null"]},
                    "line_total": {"type": ["number", "null"]},
                    "tax_rate": {"type": ["number", "null"]},
                },
                "required": ["description"],
            },
        },
    },
    "required": ["document_type", "currency", "line_items"],
}

HEADER_EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "document_type": {"type": "string"},
        "invoice_number": {"type": ["string", "null"]},
        "invoice_date": {"type": ["string", "null"]},
        "contract_number": {"type": ["string", "null"]},
        "contract_date": {"type": ["string", "null"]},
        "supplier_name": {"type": ["string", "null"]},
        "supplier_inn": {"type": ["string", "null"]},
        "supplier_kpp": {"type": ["string", "null"]},
        "supplier_account": {"type": ["string", "null"]},
        "supplier_address": {"type": ["string", "null"]},
        "supplier_bank": {"type": ["string", "null"]},
        "supplier_bik": {"type": ["string", "null"]},
        "buyer_name": {"type": ["string", "null"]},
        "buyer_inn": {"type": ["string", "null"]},
        "buyer_kpp": {"type": ["string", "null"]},
        "buyer_account": {"type": ["string", "null"]},
        "buyer_address": {"type": ["string", "null"]},
        "buyer_bank": {"type": ["string", "null"]},
        "buyer_bik": {"type": ["string", "null"]},
        "currency": {"type": "string"},
        "total": {"type": ["number", "null"]},
    },
    "required": ["document_type", "currency"],
}

LINE_ITEMS_EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "document_type": {"type": "string"},
        "currency": {"type": "string"},
        "subtotal": {"type": ["number", "null"]},
        "tax": {"type": ["number", "null"]},
        "tax_rate": {"type": ["number", "null"]},
        "total": {"type": ["number", "null"]},
        "line_items": EXTRACTION_SCHEMA["properties"]["line_items"],
    },
    "required": ["document_type", "currency", "line_items"],
}

RUSSIAN_MONTHS = {
    "января": "01",
    "февраля": "02",
    "марта": "03",
    "апреля": "04",
    "мая": "05",
    "июня": "06",
    "июля": "07",
    "августа": "08",
    "сентября": "09",
    "октября": "10",
    "ноября": "11",
    "декабря": "12",
}

DOCUMENT_TYPE_ALIASES = (
    ("upd", ("упд", "универсальный передаточный документ")),
    ("invoice", ("счет", "счёт", "invoice")),
    ("act", ("акт", "act")),
    ("contract", ("контракт", "договор", "государственный контракт", "contract")),
    ("certificate", ("сертификат", "certificate")),
    ("other", ("платежное поручение", "платёжное поручение", "платежка", "платёжка")),
)

ROOT_STRING_FIELDS = {
    "document_type",
    "invoice_number",
    "invoice_date",
    "contract_number",
    "contract_date",
    "supplier_name",
    "supplier_inn",
    "supplier_kpp",
    "supplier_account",
    "supplier_address",
    "supplier_bank",
    "supplier_bik",
    "buyer_name",
    "buyer_inn",
    "buyer_kpp",
    "buyer_account",
    "buyer_address",
    "buyer_bank",
    "buyer_bik",
    "signer_name",
    "signer_position",
    "signer_basis",
    "currency",
}
ROOT_NUMBER_FIELDS = {"subtotal", "tax", "tax_rate", "total"}
LINE_ITEM_NUMBER_FIELDS = {"quantity", "unit_price", "line_total", "tax_rate"}
SUSPICIOUS_MOJIBAKE_TOKENS = ("Р", "С", "в„", "вЂ", "Ð", "Ñ")


NUMERIC_IDENTIFIER_FIELDS = {
    "supplier_inn": (10, 12),
    "buyer_inn": (10, 12),
    "supplier_kpp": (9,),
    "buyer_kpp": (9,),
    "supplier_account": (20,),
    "buyer_account": (20,),
    "supplier_bik": (9,),
    "buyer_bik": (9,),
}
OCR_DIGIT_CANDIDATES = {
    "O": ("0",),
    "o": ("0",),
    "О": ("0",),
    "о": ("0",),
    "Q": ("0",),
    "D": ("0",),
    "I": ("1",),
    "l": ("1",),
    "L": ("1",),
    "|": ("1",),
    "!": ("1",),
    "З": ("3",),
    "з": ("3",),
    "Э": ("3", "0", "9"),
    "э": ("3", "0", "9"),
    "S": ("5",),
    "s": ("5",),
    "Б": ("6", "8"),
    "б": ("6", "8"),
    "G": ("6",),
    "В": ("8",),
    "B": ("8",),
    "в": ("8",),
    "Ч": ("4",),
}

TEXT_FEW_SHOT_EXAMPLE = """
Пример:
Текст:
Акт № 15 от 10.03.2024
Исполнитель: ООО "Ромашка", ИНН 7701234567
Заказчик: ФССП России, ИНН 7700000000
Основание: Госконтракт № 12-К от 01.03.2024
Наименование услуг | Кол-во | Цена | Сумма
Обучение | 1 | 14000,00 | 14000,00
Итого: 14000,00
Без НДС

JSON:
{"document_type":"act","invoice_number":"15","invoice_date":"2024-03-10","contract_number":"12-К","contract_date":"2024-03-01","supplier_name":"ООО \"Ромашка\"","supplier_inn":"7701234567","buyer_name":"ФССП России","buyer_inn":"7700000000","supplier_kpp":null,"buyer_kpp":null,"supplier_address":null,"buyer_address":null,"supplier_bank":null,"buyer_bank":null,"signer_name":null,"signer_position":null,"signer_basis":null,"currency":"RUB","subtotal":14000.0,"tax":0.0,"tax_rate":0.0,"total":14000.0,"line_items":[{"description":"Обучение","quantity":1.0,"unit":null,"unit_price":14000.0,"line_total":14000.0,"tax_rate":0.0}]}
""".strip()

HEADER_FEW_SHOT_EXAMPLE = """
Пример:
OCR:
Исполнитель: ООО "Ромашка", ИНН 7701234567
Заказчик: ФССП России, ИНН 7700000000
Основание: Госконтракт № 12-К от 01.03.2024
Акт № 15 от 10.03.2024

JSON:
{"document_type":"act","invoice_number":"15","invoice_date":"2024-03-10","contract_number":"12-К","contract_date":"2024-03-01","supplier_name":"ООО \"Ромашка\"","supplier_inn":"7701234567","supplier_kpp":null,"supplier_address":null,"buyer_name":"ФССП России","buyer_inn":"7700000000","buyer_kpp":null,"buyer_address":null,"currency":"RUB","total":null}
""".strip()

TABLE_FEW_SHOT_EXAMPLE = """
Пример:
OCR:
Наименование услуг | Кол-во | Ед. | Цена | Сумма
Обучение | 1 | усл. ед. | 14000,00 | 14000,00
Итого: 14000,00
Без НДС

JSON:
{"document_type":"act","currency":"RUB","subtotal":14000.0,"tax":0.0,"tax_rate":0.0,"total":14000.0,"line_items":[{"description":"Обучение","quantity":1.0,"unit":"усл. ед.","unit_price":14000.0,"line_total":14000.0,"tax_rate":0.0}]}
""".strip()


class OllamaClient:
    def __init__(self) -> None:
        raw_base_urls = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
        self.base_urls = [value.strip().rstrip("/") for value in raw_base_urls.split(",") if value.strip()]
        if not self.base_urls:
            self.base_urls = ["http://localhost:11434"]
        if "http://localhost:11434" not in self.base_urls:
            self.base_urls.append("http://localhost:11434")
        self.base_url = self.base_urls[0]
        self.model = os.getenv("OLLAMA_MODEL", "qwen2.5:7b-instruct")
        self.vision_model = os.getenv("OLLAMA_VISION_MODEL", "").strip()
        self.use_mock = os.getenv("LLM_MOCK", "true").lower() == "true"
        self.keep_alive: str | int = self._parse_keep_alive(os.getenv("OLLAMA_KEEP_ALIVE", "300s"))
        self.timeout_seconds = int(os.getenv("OLLAMA_TIMEOUT_SECONDS", "300"))
        self.ocr_hint_max_chars = int(os.getenv("OCR_HINT_MAX_CHARS", "8000"))
        self.options = {"temperature": 0, "top_p": 0.9}

    def extract_document(self, ocr_text: str) -> dict[str, Any]:
        return self.extract_document_from_text(ocr_text)

    def has_vision_model(self) -> bool:
        return bool(self.vision_model)

    def extract_document_from_text(self, source_text: str) -> dict[str, Any]:
        if self.use_mock:
            return self._mock_response(source_text)

        prompt = self._build_text_prompt(source_text)
        parsed = self._chat(
            model=self.model,
            schema=EXTRACTION_SCHEMA,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
        )
        if isinstance(parsed, dict):
            return self._normalize_document_payload(parsed)
        return self._mock_response(source_text)

    def extract_document_from_images(
        self,
        images: list[bytes],
        hint_text: str | None = None,
        *,
        focus: str = "full",
    ) -> dict[str, Any]:
        if not self.has_vision_model():
            raise RuntimeError("vision model is not configured")
        if self.use_mock:
            return self._mock_response(hint_text or "")

        if focus == "header":
            schema = HEADER_EXTRACTION_SCHEMA
        elif focus == "table":
            schema = LINE_ITEMS_EXTRACTION_SCHEMA
        else:
            schema = EXTRACTION_SCHEMA
        prompt = self._build_vision_prompt(hint_text=hint_text, focus=focus)
        b64_images = [base64.b64encode(img).decode("ascii") for img in images]
        parsed = self._chat(
            model=self.vision_model,
            schema=schema,
            keep_alive=self.keep_alive,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt, "images": b64_images},
            ],
        )
        if isinstance(parsed, dict):
            return self._normalize_document_payload(parsed)

        if hint_text and hint_text != "OCR fallback produced no text.":
            return self.extract_document_from_text(hint_text)

        raise ValueError("vision model failed, no fallback text available")

    def extract_document_header_from_images(
        self,
        images: list[bytes],
        hint_text: str | None = None,
    ) -> dict[str, Any]:
        return self.extract_document_from_images(images, hint_text=hint_text, focus="header")

    def extract_document_line_items_from_images(
        self,
        images: list[bytes],
        hint_text: str | None = None,
    ) -> dict[str, Any]:
        return self.extract_document_from_images(images, hint_text=hint_text, focus="table")

    def _build_text_prompt(self, source_text: str) -> str:
        return (
            "Извлеки структуру из OCR-текста российского бухгалтерского документа.\n"
            "Правила:\n"
            "- Верни только JSON по схеме.\n"
            "- Не переводи текст и не меняй язык значений.\n"
            "- Если видишь шаблон 'Название организации, ИНН 1234567890', то название до ИНН — это организация.\n"
            "- Для акта/счета номер и дата берутся из заголовка документа.\n"
            "- Для строки 'Основание', 'Госконтракт' или 'Контракт' извлекай номер и дату контракта.\n"
            "- Для договоров и государственных контрактов поле total — это цена контракта, если она явно указана.\n"
            "- Для платежного поручения: supplier_* — это плательщик, buyer_* — это получатель. Банк плательщика и банк получателя не являются контрагентами.\n"
            "- Для таблиц: Кол-во -> quantity, Ед. -> unit, Цена -> unit_price, Сумма -> line_total.\n"
            "- Если указано 'Без НДС', 'Без налога (НДС)' или 'НДС не облагается', верни tax=0 и tax_rate=0.\n"
            "- Исправляй только очевидные OCR-ошибки в цифрах, если иначе реквизит не получается.\n"
            "- Используй null для невидимых или отсутствующих значений.\n\n"
            f"{TEXT_FEW_SHOT_EXAMPLE}\n\n"
            f"OCR text:\n{source_text[: self.ocr_hint_max_chars]}"
        )

    def _build_vision_prompt(self, *, hint_text: str | None, focus: str) -> str:
        rules = [
            "Верни только JSON по схеме.",
            "Читай документ как есть, включая кириллицу, штампы и таблицы.",
            "Не переводи текст и не заменяй кириллицу на другой язык.",
            "Главный тип документа определяй по заголовку первой страницы: 'Государственный контракт' или 'Договор' -> contract, 'Акт' -> act, 'Счет' или 'Счёт' -> invoice, 'УПД' -> upd.",
            "Если видишь шаблон 'Название организации, ИНН 1234567890', то название до ИНН — это организация.",
            "Для договоров и государственных контрактов поле total — это 'цена контракта', если она явно видна.",
            "Для платежного поручения supplier_* — это плательщик, buyer_* — это получатель. Не путай банки-посредники с реальными контрагентами.",
            "Для числовых реквизитов возвращай строки с цифрами и исправляй только очевидные OCR-ошибки O/О->0, I/l->1, З->3, Б/б->6, если без этого реквизит не читается.",
            "Даты всегда возвращай в YYYY-MM-DD.",
            "Рубли возвращай как RUB.",
            "Ничего не выдумывай, невидимые поля оставляй null.",
        ]
        if focus == "header":
            rules.append(
                "Сосредоточься на шапке документа: поставщик/исполнитель, покупатель/заказчик, номер и дата документа, номер и дата контракта из строки 'Основание', ИНН/КПП, адреса и итоговая сумма."
            )
            example = HEADER_FEW_SHOT_EXAMPLE
        elif focus == "table":
            rules.append(
                "Сосредоточься на табличной части и итогах. quantity берется из колонки 'Кол-во', unit из 'Ед.', unit_price из 'Цена', line_total из 'Сумма'. Не путай итог документа с количеством."
            )
            example = TABLE_FEW_SHOT_EXAMPLE
        else:
            rules.append(
                "Извлеки полный документ: шапку, реквизиты, итоговые суммы и позиции. Если есть конфликт между OCR hint и изображением, выбирай то, что подтверждается и изображением, и контекстом."
            )
            example = TEXT_FEW_SHOT_EXAMPLE

        prompt = "Извлеки документ в JSON.\nПравила:\n- " + "\n- ".join(rules)
        prompt += f"\n\n{example}"
        ocr_hint = self._prepare_hint_text(hint_text)
        if ocr_hint:
            prompt += f"\n\nOCR hint for ambiguous text:\n{ocr_hint}"
        return prompt

    def _prepare_hint_text(self, hint_text: str | None) -> str:
        if not hint_text:
            return ""
        cleaned = hint_text.strip()
        if not cleaned or cleaned == "OCR fallback produced no text.":
            return ""
        return cleaned[: self.ocr_hint_max_chars]

    def _parse_ollama_response_bytes(self, raw_content: bytes, *, content_key: str) -> Any:
        payload = json.loads(raw_content.decode("utf-8"))
        raw = payload.get(content_key, "")
        if isinstance(raw, dict):
            raw = raw.get("content", "")
        return self._parse_json(raw)

    def _chat(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        schema: dict[str, Any],
        keep_alive: str | int | None = 0,
    ) -> Any:
        last_error: Exception | None = None
        payload = {
            "model": model,
            "messages": messages,
            "format": schema,
            "stream": False,
            "keep_alive": keep_alive,
            "options": self.options,
        }

        for base_url in self.base_urls:
            try:
                response = requests.post(
                    f"{base_url}/api/chat",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    timeout=self.timeout_seconds,
                )
                response.raise_for_status()
                self.base_url = base_url
                return self._parse_ollama_response_bytes(response.content, content_key="message")
            except requests.RequestException as exc:
                last_error = exc
                continue

        if last_error is not None:
            raise last_error
        raise RuntimeError("failed to call Ollama chat API")

    def _parse_json(self, raw: Any) -> Any:
        if isinstance(raw, dict):
            return self._repair_payload_strings(raw)
        if not isinstance(raw, str):
            return raw

        cleaned = raw.strip()
        cleaned = cleaned.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        cleaned = self._repair_text(cleaned)

        for candidate in (cleaned, *self._extract_json_candidates(cleaned)):
            try:
                return self._repair_payload_strings(json.loads(candidate))
            except json.JSONDecodeError:
                continue
        return None

    def _extract_json_candidates(self, text: str) -> list[str]:
        matches = re.findall(r"\{.*\}", text, re.DOTALL)
        return [match.strip() for match in matches]

    def _repair_payload_strings(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {key: self._repair_payload_strings(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._repair_payload_strings(item) for item in value]
        if isinstance(value, str):
            return self._repair_text(value)
        return value

    def _repair_text(self, text: str) -> str:
        if not text:
            return text

        candidate = unicodedata.normalize("NFKC", text).replace("\u00a0", " ")
        variants = [candidate]

        for source_encoding in ("cp1251", "latin1"):
            try:
                repaired = candidate.encode(source_encoding).decode("utf-8")
            except Exception:
                continue
            variants.append(repaired)

        best = max(variants, key=self._score_text_quality)
        return best.strip()

    def _score_text_quality(self, text: str) -> tuple[int, int, int]:
        suspicious = sum(text.count(token) for token in SUSPICIOUS_MOJIBAKE_TOKENS)
        cyrillic = len(re.findall(r"[А-Яа-яЁё]", text))
        replacement = text.count("?") + text.count("\ufffd")
        return (cyrillic - suspicious - replacement, -suspicious, -replacement)

    def _normalize_document_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        normalized: dict[str, Any] = {"line_items": []}

        for field in ROOT_STRING_FIELDS:
            normalized[field] = self._normalize_root_string(field, payload.get(field))

        for field in ROOT_NUMBER_FIELDS:
            normalized[field] = self._to_float_or_none(payload.get(field))

        line_items: list[dict[str, Any]] = []
        for item in payload.get("line_items") or []:
            if not isinstance(item, dict):
                continue
            normalized_item = {
                "description": self._clean_string(item.get("description")) or "",
                "unit": self._clean_string(item.get("unit")),
            }
            for field in LINE_ITEM_NUMBER_FIELDS:
                normalized_item[field] = self._to_float_or_none(item.get(field))
            line_items.append(normalized_item)

        normalized["document_type"] = self._normalize_document_type(normalized.get("document_type"))
        normalized["currency"] = self._normalize_currency(normalized.get("currency"))
        normalized["line_items"] = line_items

        if not normalized["line_items"]:
            normalized["line_items"] = []

        if normalized["document_type"] is None:
            normalized["document_type"] = "other"
        if normalized["currency"] is None:
            normalized["currency"] = "RUB"

        return normalized

    def _normalize_root_string(self, field: str, value: Any) -> str | None:
        if field in {"invoice_date", "contract_date"}:
            return self._normalize_date(value)
        if field in {"invoice_number", "contract_number"}:
            return self._normalize_identifier(value)
        if field in {"supplier_inn", "buyer_inn"}:
            return self._normalize_inn(value)
        if field in NUMERIC_IDENTIFIER_FIELDS:
            return self._normalize_numeric_identifier(value, expected_lengths=NUMERIC_IDENTIFIER_FIELDS[field])
        if field == "document_type":
            return self._clean_string(value)
        if field == "currency":
            return self._clean_string(value)
        return self._clean_string(value)

    def _clean_string(self, value: Any) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            value = str(value)

        cleaned = self._repair_text(value)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if not cleaned:
            return None
        if cleaned.lower() in {"null", "none", "n/a", "не указано", "отсутствует"}:
            return None
        return cleaned

    def _normalize_document_type(self, value: str | None) -> str | None:
        cleaned = self._clean_string(value)
        if not cleaned:
            return None

        lower = cleaned.lower()
        matches: list[tuple[int, int, str]] = []
        for canonical, aliases in DOCUMENT_TYPE_ALIASES:
            for alias in aliases:
                position = lower.find(alias)
                if position >= 0:
                    matches.append((position, -len(alias), canonical))

        if matches:
            matches.sort()
            return matches[0][2]
        return lower

    def _normalize_identifier(self, value: Any) -> str | None:
        cleaned = self._clean_string(value)
        if not cleaned:
            return None

        normalized = cleaned
        normalized = re.sub(r"(?i)(?<!\w)(?:мй|йа|n[oо]?|no)\s*(?=[A-ZА-Я0-9])", "№ ", normalized)
        normalized = re.sub(r"(?i)\bno\b\.?\s*", "№ ", normalized)
        normalized = re.sub(r"(?i)\bN[oо]\b\.?\s*", "№ ", normalized)
        normalized = re.sub(r"\s+", " ", normalized).strip()
        normalized = normalized.replace("—", "-").replace("–", "-")
        return normalized

    def _normalize_currency(self, value: str | None) -> str | None:
        cleaned = self._clean_string(value)
        if not cleaned:
            return None

        lower = cleaned.lower()
        if any(token in lower for token in ("rub", "rur", "руб", "₽")):
            return "RUB"
        if len(cleaned) <= 5:
            return cleaned.upper()
        return cleaned

    def _normalize_date(self, value: Any) -> str | None:
        cleaned = self._clean_string(value)
        if not cleaned:
            return None

        iso_match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", cleaned)
        if iso_match:
            return cleaned

        numeric_match = re.search(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", cleaned)
        if numeric_match:
            day, month, year = numeric_match.groups()
            return f"{year}-{int(month):02d}-{int(day):02d}"

        month_match = re.search(
            r"(\d{1,2})\s+([А-Яа-яЁё]+)\s+(\d{4})",
            cleaned,
            re.IGNORECASE,
        )
        if month_match:
            day, month_name, year = month_match.groups()
            month = RUSSIAN_MONTHS.get(month_name.lower())
            if month:
                return f"{year}-{month}-{int(day):02d}"

        return None

    def _to_float_or_none(self, value: Any) -> float | None:
        if value is None or value == "":
            return None
        if isinstance(value, (int, float)):
            return float(value)
        if not isinstance(value, str):
            value = str(value)

        cleaned = self._repair_text(value)
        cleaned = cleaned.replace("\u00a0", " ").strip()
        if not cleaned:
            return None

        cleaned = re.sub(r"(?<=\d)-(?=\d{2}(?:\D|$))", ".", cleaned)
        cleaned = re.sub(r"(?<=\d)\s+(?=\d{3}(?:\D|$))", "", cleaned)
        cleaned = re.sub(r"[^0-9,.\-]", "", cleaned)
        if not cleaned or cleaned in {"-", ".", ","}:
            return None

        if "," in cleaned and "." in cleaned:
            if cleaned.rfind(",") > cleaned.rfind("."):
                cleaned = cleaned.replace(".", "").replace(",", ".")
            else:
                cleaned = cleaned.replace(",", "")
        elif "," in cleaned:
            cleaned = cleaned.replace(",", ".")

        try:
            return float(cleaned)
        except ValueError:
            return None

    def _parse_keep_alive(self, value: str) -> str | int:
        cleaned = value.strip()
        if cleaned in {"0", "-1"}:
            return int(cleaned)
        if re.fullmatch(r"-?\d+", cleaned):
            return f"{cleaned}s"
        return cleaned

    def _normalize_inn(self, value: Any) -> str | None:
        return self._normalize_numeric_identifier(value, expected_lengths=(10, 12), require_inn_checksum=True)

    def _normalize_numeric_identifier(
        self,
        value: Any,
        *,
        expected_lengths: tuple[int, ...],
        require_inn_checksum: bool = False,
    ) -> str | None:
        cleaned = self._clean_string(value)
        if not cleaned:
            return None

        alnum = re.sub(r"[^0-9A-Za-zА-Яа-яЁё]", "", cleaned)
        if not alnum:
            return None

        digits_only = re.sub(r"\D", "", alnum)
        if digits_only and len(digits_only) in expected_lengths:
            if not require_inn_checksum or self._is_valid_inn(digits_only):
                return digits_only

        candidates = self._generate_numeric_candidates(alnum, expected_lengths)
        for candidate in candidates:
            if require_inn_checksum:
                if self._is_valid_inn(candidate):
                    return candidate
            else:
                return candidate

        if digits_only and len(digits_only) in expected_lengths:
            return digits_only
        return None

    def _generate_numeric_candidates(self, value: str, expected_lengths: tuple[int, ...]) -> list[str]:
        variants: list[tuple[str, ...]] = []
        for char in value:
            if char.isdigit():
                variants.append((char,))
                continue
            options = OCR_DIGIT_CANDIDATES.get(char)
            if options is None:
                continue
            variants.append(options)

        if not variants:
            return []

        candidates: list[str] = []
        for combo in product(*variants):
            candidate = "".join(combo)
            if len(candidate) not in expected_lengths:
                continue
            if candidate not in candidates:
                candidates.append(candidate)
            if len(candidates) >= 64:
                break
        return candidates

    def _is_valid_inn(self, digits: str) -> bool:
        if not digits.isdigit():
            return False
        if len(digits) == 10:
            checksum = sum(int(digits[idx]) * factor for idx, factor in enumerate((2, 4, 10, 3, 5, 9, 4, 6, 8)))
            return str((checksum % 11) % 10) == digits[9]
        if len(digits) == 12:
            checksum11 = sum(
                int(digits[idx]) * factor for idx, factor in enumerate((7, 2, 4, 10, 3, 5, 9, 4, 6, 8))
            )
            checksum12 = sum(
                int(digits[idx]) * factor for idx, factor in enumerate((3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8))
            )
            return str((checksum11 % 11) % 10) == digits[10] and str((checksum12 % 11) % 10) == digits[11]
        return False

    def _mock_response(self, ocr_text: str) -> dict[str, Any]:
        number_match = re.search(
            r"(?:счет|счёт|акт|договор|контракт|invoice|document)[^\n]*?([A-ZА-Я0-9][A-ZА-Я0-9\-/]+)",
            ocr_text,
            re.IGNORECASE,
        )
        date_match = re.search(r"(\d{2}[./-]\d{2}[./-]\d{4})", ocr_text)
        total_match = re.search(
            r"(?:итого|цена контракта|total)[^\d]{0,24}(\d[\d\s.,]*)",
            ocr_text,
            re.IGNORECASE,
        )

        total = self._to_float_or_none(total_match.group(1)) if total_match else 0.0
        return {
            "document_type": "invoice",
            "invoice_number": number_match.group(1) if number_match else None,
            "invoice_date": self._normalize_date(date_match.group(1)) if date_match else None,
            "supplier_name": None,
            "buyer_name": None,
            "currency": "RUB",
            "subtotal": total,
            "tax": 0.0 if total else None,
            "tax_rate": 0.0 if total else None,
            "total": total,
            "line_items": [
                {
                    "description": "Распознанная позиция",
                    "quantity": 1.0 if total else None,
                    "unit": "шт",
                    "unit_price": total or None,
                    "line_total": total or None,
                    "tax_rate": 0.0 if total else None,
                }
            ]
            if total
            else [],
        }


def _normalize_identifier_override(self: OllamaClient, value: Any) -> str | None:
    cleaned = self._clean_string(value)
    if not cleaned:
        return None

    normalized = cleaned
    normalized = re.sub(r"(?i)(?<!\w)(?:мй|йа|йо|ио|n[oо0]?|no)\s*(?=[A-ZА-Я0-9])", "№ ", normalized)
    normalized = re.sub(r"(?i)\bno\b\.?\s*", "№ ", normalized)
    normalized = re.sub(r"(?i)\bN[oо0]\b\.?\s*", "№ ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    normalized = normalized.replace("—", "-").replace("–", "-")
    return normalized


def _normalize_date_override(self: OllamaClient, value: Any) -> str | None:
    cleaned = self._clean_string(value)
    if not cleaned:
        return None

    if re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", cleaned):
        return cleaned

    numeric_match = re.search(r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})", cleaned)
    if numeric_match:
        day, month, year = numeric_match.groups()
        if len(year) == 2:
            year = f"20{year}"
        return f"{year}-{int(month):02d}-{int(day):02d}"

    month_match = re.search(
        r"(\d{1,2})\s+([А-Яа-яЁё]+)\s+(\d{4})",
        cleaned,
        re.IGNORECASE,
    )
    if month_match:
        day, month_name, year = month_match.groups()
        month = RUSSIAN_MONTHS.get(month_name.lower())
        if month:
            return f"{year}-{month}-{int(day):02d}"

    return None


OllamaClient._normalize_identifier = _normalize_identifier_override
OllamaClient._normalize_date = _normalize_date_override
