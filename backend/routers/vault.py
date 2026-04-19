from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.database import get_db
from core.dependencies import get_current_user, require_roles
from models.all_models import Tenant, User
from services.audit.audit_service import log_event
from services.vault.vault_client import retrieve_secret, store_secret

router = APIRouter(prefix="/vault", tags=["vault"])


class StoreSecretRequest(BaseModel):
    service: str
    key_name: str
    value: str


class RetrieveSecretRequest(BaseModel):
    vault_ref: str


@router.post("/store")
def store(payload: StoreSecretRequest, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "analyst"))):
    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    try:
        vault_ref = store_secret(tenant.slug, payload.service, payload.key_name, payload.value)
    except Exception as exc:
        return {"ok": False, "vault_ref": None, "error": str(exc)[:300]}
    log_event(
        db,
        user.tenant_id,
        user.id,
        "CREDENTIAL_STORED",
        "vault_secret",
        vault_ref,
        metadata_json={"service": payload.service, "key_name": payload.key_name},
    )
    return {"ok": True, "vault_ref": vault_ref, "error": None}


@router.post("/retrieve")
def retrieve(payload: RetrieveSecretRequest, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    # Restricted to admin since this returns plaintext.
    if not payload.vault_ref.startswith("vault://"):
        raise HTTPException(status_code=400, detail="Invalid vault ref")
    try:
        value = retrieve_secret(payload.vault_ref)
    except Exception as exc:
        return {"ok": False, "value": None, "error": str(exc)[:300]}
    return {"ok": True, "value": value, "error": None}
