from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.database import get_db
from core.dependencies import get_current_user, require_roles
from models.all_models import Adapter, Document, User
from services.audit.audit_service import log_event
from services.registry.adapter_matcher import match_adapters

router = APIRouter(prefix="/registry", tags=["registry"])


class AdapterCreateRequest(BaseModel):
    adapter_id: str
    name: str
    service_category: str
    description: str
    supported_versions: list[str]
    deprecated_versions: list[str] = []
    input_fields: list[str] = []
    output_fields: list[str] = []


@router.get("/adapters")
def list_adapters(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return db.query(Adapter).all()


@router.post("/adapters")
def create_adapter(payload: AdapterCreateRequest, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    existing = db.query(Adapter).filter(Adapter.adapter_id == payload.adapter_id).first()
    if existing:
        raise HTTPException(status_code=400, detail="Adapter already exists")
    adapter = Adapter(
        adapter_id=payload.adapter_id,
        name=payload.name,
        service_category=payload.service_category,
        description=payload.description,
        supported_versions=payload.supported_versions,
        deprecated_versions=payload.deprecated_versions,
        input_schema={"fields": payload.input_fields},
        output_schema={"fields": payload.output_fields},
        hooks_supported=["pre_request", "post_response", "on_error", "on_timeout"],
        default_config_template={"enabled": True},
    )
    db.add(adapter)
    db.commit()
    log_event(db, user.tenant_id, user.id, "ADAPTER_CREATED", "adapter", payload.adapter_id)
    return {"status": "created", "adapter_id": payload.adapter_id}


@router.get("/match/{document_id}")
def match(document_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = db.query(Document).filter(Document.id == document_id, Document.tenant_id == user.tenant_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    adapters = db.query(Adapter).all()
    return {"document_id": document_id, "matches": match_adapters(doc.parsed_json.get("services", []), adapters)}
