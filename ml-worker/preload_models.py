from __future__ import annotations

import io
import logging
import os

from PIL import Image, ImageDraw

from worker import MATCHER, SETTINGS, get_ocr_engine, run_ocr


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("model-preload")


def preload_ocr() -> None:
    logger.info("initializing PaddleOCR with lang=%s gpu=%s", os.getenv("OCR_LANG", "ru"), SETTINGS.ocr_use_gpu)
    engine = get_ocr_engine()

    # A tiny warm-up image forces the OCR weights to be downloaded and loaded.
    image = Image.new("RGB", (640, 160), "white")
    draw = ImageDraw.Draw(image)
    draw.text((24, 56), "Счет 123 Итого 1200", fill="black")

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)
    lines = len([line for line in run_ocr(engine, buffer.getvalue()).splitlines() if line.strip()])
    logger.info("PaddleOCR warm-up finished, detected blocks=%s", lines)


def preload_semantic_model() -> None:
    if not SETTINGS.enable_semantic_matching:
        logger.info("semantic matching disabled, skipping sentence-transformer preload")
        return

    logger.info("loading sentence-transformer model %s", SETTINGS.sentence_transformer_model)
    model = MATCHER._get_model()
    _ = model.encode(["тестовая номенклатура"], normalize_embeddings=True)
    logger.info("sentence-transformer warm-up finished")


if __name__ == "__main__":
    preload_ocr()
    preload_semantic_model()
    logger.info("all model warm-ups completed")
