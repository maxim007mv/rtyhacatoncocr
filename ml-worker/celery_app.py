from __future__ import annotations

import os

from celery import Celery
from kombu import Queue


def _broker_url() -> str:
    user = os.getenv("RABBITMQ_DEFAULT_USER", "ocr")
    password = os.getenv("RABBITMQ_DEFAULT_PASS", "ocr")
    host = os.getenv("RABBITMQ_HOST", "localhost")
    port = os.getenv("RABBITMQ_PORT", "5672")
    return f"amqp://{user}:{password}@{host}:{port}//"


def _redis_backend() -> str:
    host = os.getenv("REDIS_HOST", "localhost")
    port = os.getenv("REDIS_PORT", "6379")
    return f"redis://{host}:{port}/0"


task_queue = os.getenv("RABBITMQ_QUEUE", "ocr_tasks")

celery_app = Celery(
    "ocr_worker",
    broker=_broker_url(),
    backend=_redis_backend(),
    include=["worker"],
)

celery_app.conf.update(
    task_default_queue=task_queue,
    task_queues=(Queue(task_queue, routing_key=task_queue),),
    task_default_routing_key=task_queue,
    task_create_missing_queues=True,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    broker_connection_retry_on_startup=True,
)
