from celery import Celery

from core.config import settings

celery_app = Celery("finspark", broker=settings.REDIS_URL, backend=settings.REDIS_URL)
