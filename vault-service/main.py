import base64
import os
import time
from datetime import datetime

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from sqlalchemy import DateTime, LargeBinary, String, create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Mapped, Session, declarative_base, mapped_column, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg2://finspark:finspark@postgres:5432/finspark")
MASTER_KEY_B64 = os.getenv("VAULT_MASTER_KEY", "")
MASTER_KEY = base64.urlsafe_b64decode(MASTER_KEY_B64 + "=" * (-len(MASTER_KEY_B64) % 4))[:32] if MASTER_KEY_B64 else b"0" * 32

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()


class VaultSecret(Base):
    __tablename__ = "vault_secrets"
    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    cipher_text: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class StoreReq(BaseModel):
    key: str
    value: str


class RetrieveReq(BaseModel):
    key: str


app = FastAPI(title="Vault Service", version="1.0.0")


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
def startup():
    wait_for_database()
    Base.metadata.create_all(bind=engine)


@app.post("/vault/store")
def store(req: StoreReq):
    aes = AESGCM(MASTER_KEY)
    nonce = os.urandom(12)
    cipher = aes.encrypt(nonce, req.value.encode(), None)
    db: Session = SessionLocal()
    try:
        existing = db.query(VaultSecret).filter(VaultSecret.key == req.key).first()
        if existing:
            existing.nonce = nonce
            existing.cipher_text = cipher
        else:
            db.add(VaultSecret(key=req.key, nonce=nonce, cipher_text=cipher))
        db.commit()
    finally:
        db.close()
    return {"status": "stored", "vault_ref": f"vault://{req.key}"}


@app.post("/vault/retrieve")
def retrieve(req: RetrieveReq):
    db: Session = SessionLocal()
    try:
        secret = db.query(VaultSecret).filter(VaultSecret.key == req.key).first()
        if not secret:
            raise HTTPException(status_code=404, detail="Secret not found")
        value = AESGCM(MASTER_KEY).decrypt(secret.nonce, secret.cipher_text, None).decode()
        return {"key": req.key, "value": value}
    finally:
        db.close()


@app.get("/health")
def health():
    return {"ok": True, "service": "vault"}
