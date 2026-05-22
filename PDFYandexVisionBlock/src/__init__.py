from __future__ import annotations

import base64
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import requests
from PyPDF2 import PdfReader

try:
    from puzzle_logger import log_decorator, window_logger  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - fallback for local development
    def _identity_decorator(func=None, *args, **kwargs):
        if func is None:
            def wrapper(inner_func):
                return inner_func

            return wrapper
        return func

    log_decorator = _identity_decorator
    window_logger = _identity_decorator


VISION_ENDPOINT = "https://vision.api.cloud.yandex.net/vision/v1/batchAnalyze"
IAM_TOKEN_ENDPOINT = "https://iam.api.cloud.yandex.net/iam/v1/tokens"
PRIMARY_FEATURE_TYPE = "DOCUMENT_RECOGNITION"
FALLBACK_FEATURE_TYPE = "TEXT_DETECTION"

DOC_TYPES = [
    ("Платежное поручение", re.compile(r"платежн[ое]* поручен", re.IGNORECASE)),
    ("Счет-фактура", re.compile(r"счет[- ]фактур", re.IGNORECASE)),
    ("Накладная", re.compile(r"накладн", re.IGNORECASE)),
    ("Акт", re.compile(r"\bАкт\b", re.IGNORECASE)),
    ("Договор", re.compile(r"\bдоговор\b", re.IGNORECASE)),
    ("Контракт", re.compile(r"\bконтракт\b", re.IGNORECASE)),
    ("Счет", re.compile(r"\bсчет\b", re.IGNORECASE)),
    ("УПД", re.compile(r"\bУПД\b", re.IGNORECASE)),
]

ROLE_PATTERNS = {
    "supplier": re.compile(r"(поставщик|продавец|исполнитель|подрядчик)[:\-\s]*([^\n]+)", re.IGNORECASE),
    "buyer": re.compile(r"(покупатель|заказчик|плательщик|получатель)[:\-\s]*([^\n]+)", re.IGNORECASE),
}

NUMBER_PATTERNS = [
    re.compile(r"(?:№|N|No\.?|номер)\s*([\w\-/]+)", re.IGNORECASE),
    re.compile(r"\b(\d{1,6}[\w\-/]*)\b"),
]

DATE_PATTERNS = [
    re.compile(r"(\d{2}[./-]\d{2}[./-]\d{4})"),
    re.compile(r"(\d{2}[./-]\d{2}[./-]\d{2})"),
]

AMOUNT_PATTERNS = [
    re.compile(r"(?:итого|всего|к оплате|сумма)[:\-\s]*([\d\s.,]+)", re.IGNORECASE),
    re.compile(r"([\d\s]{1,15}[,\.\-][\d]{2})\s*(?:руб|₽)?", re.IGNORECASE),
]

ITEM_LINE_PATTERN = re.compile(
    r"^(?P<name>.+?)\s+(?P<qty>\d+(?:[.,]\d+)?)\s+(?P<price>\d+(?:[.,]\d{2})?)\s+(?P<sum>\d+(?:[.,]\d{2})?)$"
)


class DocumentRecognitionError(RuntimeError):
    pass


class YandexVisionAuthError(DocumentRecognitionError):
    pass


class YandexVisionQuotaError(DocumentRecognitionError):
    pass


class YandexVisionNetworkError(DocumentRecognitionError):
    pass


class YandexVisionResponseError(DocumentRecognitionError):
    pass


@dataclass(slots=True)
class ExtractedDocument:
    document_type: str | None
    number: str | None
    date: str | None
    total_amount: str | None
    counterparties: dict[str, Any]
    items: list[dict[str, Any]]
    text: str
    tables: list[Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "document_type": self.document_type,
            "number": self.number,
            "date": self.date,
            "total_amount": self.total_amount,
            "counterparties": self.counterparties,
            "items": self.items,
            "text": self.text,
            "tables": self.tables,
        }


def _normalize_language(language: str | None) -> str:
    value = (language or "mixed").strip().lower()
    if value in {"ru", "русский", "russian"}:
        return "ru"
    if value in {"en", "английский", "english"}:
        return "en"
    return "mixed"


def _normalize_output_format(output_format: str | None) -> str:
    value = (output_format or "dict").strip().lower()
    return "json" if value == "json" else "dict"


def _read_pdf_base64(file_path: str) -> tuple[str, bytes]:
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF-файл не найден: {file_path}")
    if not path.is_file():
        raise DocumentRecognitionError(f"Указанный путь не является файлом: {file_path}")

    pdf_bytes = path.read_bytes()
    encoded = base64.b64encode(pdf_bytes).decode("ascii")
    return encoded, pdf_bytes


def _extract_pdf_text_locally(pdf_bytes: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
    except Exception:
        return ""
    text_chunks: list[str] = []
    for page in reader.pages:
        try:
            page_text = page.extract_text() or ""
        except Exception:
            page_text = ""
        if page_text.strip():
            text_chunks.append(page_text)
    return "\n".join(text_chunks).strip()


def _request_payload(folder_id: str, pdf_base64: str, language: str, feature_type: str) -> dict[str, Any]:
    feature: dict[str, Any] = {
        "type": feature_type,
    }
    if feature_type == FALLBACK_FEATURE_TYPE:
        language_codes = [language] if language in {"ru", "en"} else ["ru", "en"]
        feature["text_detection_config"] = {"language_codes": language_codes}

    payload: dict[str, Any] = {
        "folderId": folder_id,
        "analyze_specs": [
            {
                "content": pdf_base64,
                "mime_type": "application/pdf",
                "features": [feature],
            }
        ],
    }
    return payload


def _post_batch_analyze(token: str, folder_id: str, pdf_base64: str, language: str) -> dict[str, Any]:
    def _headers(auth_scheme: str) -> dict[str, str]:
        return {
            "Authorization": f"{auth_scheme} {token}",
            "Content-Type": "application/json",
        }

    def _perform(feature_type: str, auth_scheme: str, auth_token: str) -> requests.Response:
        payload = _request_payload(folder_id, pdf_base64, language, feature_type)
        try:
            headers = {
                "Authorization": f"{auth_scheme} {auth_token}",
                "Content-Type": "application/json",
            }
            return requests.post(VISION_ENDPOINT, headers=headers, json=payload, timeout=120)
        except requests.exceptions.Timeout as exc:
            raise YandexVisionNetworkError("Превышено время ожидания ответа от Yandex Vision.") from exc
        except requests.exceptions.RequestException as exc:
            raise YandexVisionNetworkError(f"Сетевая ошибка при обращении к Yandex Vision: {exc}") from exc

    def _parse_response(response: requests.Response, feature_type: str) -> dict[str, Any]:
        if response.status_code in {401, 403}:
            raise YandexVisionAuthError("Неверный токен или недостаточно прав для доступа к Yandex Vision.")
        if response.status_code == 429:
            raise YandexVisionQuotaError("Превышена квота или лимит запросов Yandex Vision.")
        if response.status_code >= 500:
            raise YandexVisionNetworkError(
                f"Сервис Yandex Vision вернул ошибку {response.status_code}: {response.text[:500]}"
            )

        try:
            response.raise_for_status()
        except requests.exceptions.HTTPError as exc:
            raise YandexVisionResponseError(
                f"HTTP-ошибка Yandex Vision {response.status_code} при feature={feature_type}: {response.text[:500]}"
            ) from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise YandexVisionResponseError("Некорректный JSON-ответ от Yandex Vision.") from exc

        if not isinstance(data, dict):
            raise YandexVisionResponseError("Неверная структура ответа от Yandex Vision.")
        return data

    def _exchange_oauth_to_iam(oauth_token: str) -> str | None:
        payload = {"yandexPassportOauthToken": oauth_token}
        try:
            response = requests.post(IAM_TOKEN_ENDPOINT, json=payload, timeout=60)
        except requests.exceptions.RequestException:
            return None
        if response.status_code != 200:
            return None
        try:
            data = response.json()
        except ValueError:
            return None
        iam_token = data.get("iamToken")
        return iam_token if isinstance(iam_token, str) and iam_token.strip() else None

    for auth_scheme, auth_token in (("Api-Key", token), ("Bearer", token)):
        primary_response = _perform(PRIMARY_FEATURE_TYPE, auth_scheme, auth_token)
        if primary_response.status_code == 400 and "invalid value" in primary_response.text.lower():
            try:
                fallback_response = _perform(FALLBACK_FEATURE_TYPE, auth_scheme, auth_token)
                return _parse_response(fallback_response, FALLBACK_FEATURE_TYPE)
            except YandexVisionAuthError:
                if auth_scheme == "Bearer":
                    continue
                raise

        try:
            return _parse_response(primary_response, PRIMARY_FEATURE_TYPE)
        except YandexVisionAuthError:
            if auth_scheme == "Bearer":
                continue
            raise

    iam_token = _exchange_oauth_to_iam(token)
    if iam_token:
        for feature_type in (PRIMARY_FEATURE_TYPE, FALLBACK_FEATURE_TYPE):
            response = _perform(feature_type, "Bearer", iam_token)
            if response.status_code == 400 and "invalid value" in response.text.lower() and feature_type == PRIMARY_FEATURE_TYPE:
                continue
            return _parse_response(response, feature_type)

    raise YandexVisionAuthError("Неверный токен или недостаточно прав для доступа к Yandex Vision.")


def _walk_strings(node: Any) -> Iterable[str]:
    if isinstance(node, str):
        value = node.strip()
        if value:
            yield value
    elif isinstance(node, dict):
        for key, value in node.items():
            if key.lower() in {"text", "value", "content", "recognizedtext", "fulltext", "plaintext"}:
                if isinstance(value, str) and value.strip():
                    yield value.strip()
            yield from _walk_strings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk_strings(item)


def _collect_tables(node: Any) -> list[Any]:
    tables: list[Any] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key.lower() in {"tables", "table", "tablerecognition", "recognizedtables"}:
                if isinstance(value, list):
                    tables.extend(value)
                else:
                    tables.append(value)
            tables.extend(_collect_tables(value))
    elif isinstance(node, list):
        for item in node:
            tables.extend(_collect_tables(item))
    return tables


def _extract_text_detection_lines(node: Any) -> list[str]:
    lines: list[str] = []
    if isinstance(node, dict):
        text_detection = node.get("textDetection")
        if isinstance(text_detection, dict):
            for page in text_detection.get("pages", []):
                if not isinstance(page, dict):
                    continue
                for block in page.get("blocks", []):
                    if not isinstance(block, dict):
                        continue
                    for line in block.get("lines", []):
                        if not isinstance(line, dict):
                            continue
                        words: list[str] = []
                        for word in line.get("words", []):
                            if isinstance(word, dict):
                                word_text = word.get("text")
                                if isinstance(word_text, str) and word_text.strip():
                                    words.append(word_text.strip())
                        if words:
                            lines.append(" ".join(words))
        for value in node.values():
            lines.extend(_extract_text_detection_lines(value))
    elif isinstance(node, list):
        for item in node:
            lines.extend(_extract_text_detection_lines(item))
    return lines


def _join_text_from_response(response_data: dict[str, Any]) -> str:
    extracted_lines = _extract_text_detection_lines(response_data)
    if extracted_lines:
        return "\n".join(dict.fromkeys(line.strip() for line in extracted_lines if line.strip()))

    parts: list[str] = []
    for value in _walk_strings(response_data):
        if re.fullmatch(r"[\d\s.,\-]{1,20}", value):
            continue
        parts.append(value)
    return "\n".join(dict.fromkeys(parts))


def _find_document_type(text: str) -> str | None:
    for label, pattern in DOC_TYPES:
        if pattern.search(text):
            return label
    return None


def _find_document_date(text: str) -> str | None:
    for pattern in DATE_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1)
    return None


def _normalize_amount(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.replace(" ", "").replace("\xa0", "").replace(",", ".").replace("-", ".")
    match = re.search(r"\d+(?:\.\d{1,2})?", cleaned)
    return match.group(0) if match else value.strip()


def _find_total_amount(text: str) -> str | None:
    for pattern in AMOUNT_PATTERNS:
        match = pattern.search(text)
        if match:
            return _normalize_amount(match.group(1))
    return None


def _find_document_number(text: str, document_type: str | None) -> str | None:
    normalized_text = " ".join(text.split())
    if document_type:
        context_pattern = re.compile(
            re.escape(document_type) + r".{0,120}?№\s*([\w\-/]+)",
            re.IGNORECASE,
        )
        match = context_pattern.search(normalized_text)
        if match:
            candidate = match.group(1).strip()
            if candidate and not re.fullmatch(r"\d{2}[./-]\d{2}[./-]\d{4}", candidate):
                return candidate

    search_scope = normalized_text[:2000]
    for pattern in NUMBER_PATTERNS:
        match = pattern.search(search_scope)
        if match:
            candidate = match.group(1).strip()
            if candidate and not re.fullmatch(r"\d{2}[./-]\d{2}[./-]\d{4}", candidate):
                return candidate
    return None


def _extract_counterparties(text: str) -> dict[str, Any]:
    counterparties: dict[str, Any] = {}
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    joined = "\n".join(lines)
    for role, pattern in ROLE_PATTERNS.items():
        match = pattern.search(joined)
        if match:
            raw_name = match.group(2).strip()
            inn_match = re.search(r"ИНН[:\s]*([\d\s]{10,12})", raw_name, re.IGNORECASE)
            kpp_match = re.search(r"КПП[:\s]*([\d\s]{9})", raw_name, re.IGNORECASE)
            inn = inn_match.group(1).replace(" ", "") if inn_match else None
            kpp = kpp_match.group(1).replace(" ", "") if kpp_match else None
            cleaned_name = re.split(r"ИНН|КПП", raw_name, flags=re.IGNORECASE)[0].strip(" ,;:\t")
            counterparties[role] = {
                "name": cleaned_name or raw_name,
                "inn": inn,
                "kpp": kpp,
            }
    if "supplier" not in counterparties or "buyer" not in counterparties:
        for line in lines:
            if not counterparties.get("supplier") and re.search(r"ИНН", line, re.IGNORECASE):
                counterparties.setdefault("supplier", {"name": line, "inn": None, "kpp": None})
            if not counterparties.get("buyer") and re.search(r"КПП", line, re.IGNORECASE):
                counterparties.setdefault("buyer", {"name": line, "inn": None, "kpp": None})
    return counterparties


def _parse_table_rows_from_text(text: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = ITEM_LINE_PATTERN.match(line)
        if match:
            items.append(
                {
                    "name": match.group("name").strip(),
                    "quantity": _normalize_amount(match.group("qty")),
                    "price": _normalize_amount(match.group("price")),
                    "amount": _normalize_amount(match.group("sum")),
                }
            )
    return items


def _extract_items_from_tables(tables: list[Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for table in tables:
        if isinstance(table, dict):
            rows = table.get("rows") or table.get("cells") or table.get("data") or []
        else:
            rows = table
        if not isinstance(rows, list):
            continue
        for row in rows:
            if isinstance(row, dict):
                values = [str(value).strip() for value in row.values() if str(value).strip()]
            elif isinstance(row, list):
                values = [str(value).strip() for value in row if str(value).strip()]
            else:
                values = [str(row).strip()]
            if len(values) >= 4:
                items.append(
                    {
                        "name": values[0],
                        "quantity": values[1],
                        "price": values[2],
                        "amount": values[3],
                    }
                )
    return items


def _extract_requisites(text: str, tables: list[Any]) -> ExtractedDocument:
    document_type = _find_document_type(text)
    number = _find_document_number(text, document_type)
    date = _find_document_date(text)
    total_amount = _find_total_amount(text)
    counterparties = _extract_counterparties(text)
    items = _extract_items_from_tables(tables)
    if not items:
        items = _parse_table_rows_from_text(text)
    return ExtractedDocument(
        document_type=document_type,
        number=number,
        date=date,
        total_amount=total_amount,
        counterparties=counterparties,
        items=items,
        text=text,
        tables=tables,
    )


def _coerce_response_text(response_data: dict[str, Any], local_text: str) -> str:
    text = _join_text_from_response(response_data)
    if text.strip():
        return text
    return local_text


def _build_result(
    extracted: ExtractedDocument,
    output_format: str,
    source_file: str,
    language: str,
) -> dict[str, Any] | str:
    result = extracted.to_dict()
    result.update(
        {
            "source_file": source_file,
            "language": language,
            "ok": True,
        }
    )
    if output_format == "json":
        return json.dumps(result, ensure_ascii=False, indent=2)
    return result


@window_logger
@log_decorator
def run_pdf_yandex_vision(
    token: str,
    folder_id: str,
    file_path: str,
    language: str = "mixed",
    output_format: str = "dict",
    log_marker: bool = True,
) -> dict[str, Any] | str:
    del log_marker

    if not token or not token.strip():
        raise DocumentRecognitionError("TOKEN не может быть пустым.")
    if not folder_id or not folder_id.strip():
        raise DocumentRecognitionError("FOLDER_ID не может быть пустым.")
    if not file_path or not file_path.strip():
        raise DocumentRecognitionError("FILE_PATH не может быть пустым.")

    normalized_language = _normalize_language(language)
    normalized_output_format = _normalize_output_format(output_format)

    pdf_base64, pdf_bytes = _read_pdf_base64(file_path)

    response_data = _post_batch_analyze(token.strip(), folder_id.strip(), pdf_base64, normalized_language)
    response_text = _coerce_response_text(response_data, _extract_pdf_text_locally(pdf_bytes))
    tables = _collect_tables(response_data)
    extracted = _extract_requisites(response_text, tables)
    result = _build_result(extracted, normalized_output_format, file_path, normalized_language)

    if isinstance(result, str):
        return result
    result["raw_response"] = response_data
    return result


def main(*args: Any, **kwargs: Any) -> dict[str, Any] | str:
    return run_pdf_yandex_vision(*args, **kwargs)
