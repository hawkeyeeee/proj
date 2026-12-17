import importlib
import logging
import pkgutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

import backend.models
from backend.api import automation, conferences, documents, participants, submissions
from backend.db import Base, engine

logger = logging.getLogger(__name__)

# Подключаем все модели, чтобы SQLAlchemy знала обо всех таблицах (в том числе automation_logs).
for _module in pkgutil.iter_modules(backend.models.__path__):
    importlib.import_module(f"backend.models.{_module.name}")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Таблицы создаются при запуске сервера, а не при импорте модуля: так тесты не требуют PostgreSQL.
    try:
        Base.metadata.create_all(bind=engine)
    except Exception:
        logger.exception("Не удалось создать таблицы в базе данных")
        raise
    yield


app = FastAPI(
    title="Conference Management System API",
    description="API информационной системы управления научными конференциями",
    version="0.5.0",
    lifespan=lifespan,
)

app.include_router(conferences.router)
app.include_router(participants.router)
app.include_router(submissions.router)
app.include_router(documents.router)
app.include_router(automation.router)
app.include_router(automation.internal_router)


@app.get("/health", tags=["System"])
def health_check():
    """Проверка доступности сервиса (раздел 10.6 ТЗ)."""
    return {"status": "ok"}


FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@app.get("/", include_in_schema=False)
def serve_index():
    return FileResponse(FRONTEND_DIR / "pages" / "index.html")


app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
