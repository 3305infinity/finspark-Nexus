import time

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from core.config import settings
from core.database import Base, SessionLocal, engine
from models import all_models  # noqa: F401
from routers import audit, auth, configs, documents, orchestrator, registry, simulations, tenants, vault
from seed.seed_data import ensure_registry_adapters, seed

app = FastAPI(title="FinSpark Orchestrator API", version="1.0.0")

# Browser rule: allow_origins=["*"] cannot be combined with allow_credentials=True.
_origins_raw = [o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()]
_use_star = not _origins_raw or "*" in _origins_raw or (len(_origins_raw) == 1 and _origins_raw[0] == "*")
if _use_star:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
else:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_origins_raw or ["http://localhost:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.include_router(auth.router)
app.include_router(tenants.router)
app.include_router(documents.router)
app.include_router(registry.router)
app.include_router(configs.router)
app.include_router(simulations.router)
app.include_router(orchestrator.router)
app.include_router(audit.router)
app.include_router(vault.router)


def wait_for_database(max_retries: int = 30, delay_seconds: int = 2) -> None:
    last_error: Exception | None = None
    for _ in range(max_retries):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except OperationalError as exc:
            last_error = exc
            time.sleep(delay_seconds)
    if last_error:
        raise last_error


@app.on_event("startup")
def on_startup():
    wait_for_database()
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed(db)
        ensure_registry_adapters(db)
    finally:
        db.close()


@app.get("/health")
def health():
    return {"ok": True, "service": "backend"}
