import re

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from core.database import get_db
from core.dependencies import get_current_user
from models.all_models import Document, User
from schemas.common import ParseDocumentResponse
from services.audit.audit_service import log_event
from services.parsing.field_sanity import filter_input_fields_to_evidence, normalize_field_labels
from services.parsing.intent_classifier import classify_intents
from services.parsing.entity_fields import (
    detect_entities,
    expand_entity_schema_fields,
    extend_inputs_for_dataflow,
    infer_output_fields,
    infer_output_fields_for_service,
)
from services.parsing.keyword_fields import extract_keyword_input_fields
from services.parsing.llm_parser import parse_services
from services.parsing.pdf_extractor import extract_text
from services.registry.adapter_matcher import enrich_service_labels

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post("/upload", response_model=ParseDocumentResponse)
async def upload_document(file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    content = await file.read()
    raw = extract_text(file.filename, content)
    parsed = enrich_service_labels(classify_intents(parse_services(raw), raw_text=raw))
    fields_block = parsed.get("fields") or {}
    llm_inputs = list(fields_block.get("input_fields") or [])
    keyword_inputs = extract_keyword_input_fields(raw)
    # Merge: LLM ∪ keyword (keyword path includes regex/labeled entity-field heuristics).
    merged_inputs = list(dict.fromkeys([*llm_inputs, *keyword_inputs]))
    llm_canonical = set(normalize_field_labels(llm_inputs))
    # Entity → schema fields bypass substring filter (BRDs state capabilities, not column names).
    entity_schema_inputs = expand_entity_schema_fields(detect_entities(raw))
    filtered = filter_input_fields_to_evidence(
        raw,
        merged_inputs,
        preserve_canonical_from_llm=llm_canonical,
    )
    service_types = [s.get("service_type") for s in parsed.get("services") or []]
    with_flow = extend_inputs_for_dataflow(
        [str(s) for s in service_types if s],
        list(dict.fromkeys([*filtered, *entity_schema_inputs])),
    )
    parsed["fields"] = {
        **fields_block,
        "input_fields": normalize_field_labels(with_flow),
        "detected_entities": detect_entities(raw),
    }
    fin = parsed["fields"].get("input_fields") or []
    if not (parsed["fields"].get("output_fields") or []):
        parsed["fields"]["output_fields"] = infer_output_fields(service_types)
    lowered = raw.lower()
    parsed["detected_keywords"] = {
        **(parsed.get("detected_keywords") or {}),
        "PAN": "PAN" in fin or bool(re.search(r"\bpan\b|permanent\s+account", lowered)),
        "Name": "Name" in fin,
        "DOB": "DOB" in fin,
    }

    # Shared BRD inputs; outputs are per service type (not one global list on every node).
    base_in = parsed["fields"].get("input_fields", [])
    svc_sla = parsed.get("sla") or {}
    for svc in parsed.get("services") or []:
        svc["fields"] = {
            "input_fields": base_in,
            "output_fields": infer_output_fields_for_service(svc.get("service_type")),
        }
        if svc_sla:
            svc["sla"] = svc_sla
    doc = Document(
        tenant_id=user.tenant_id,
        uploaded_by=user.id,
        filename=file.filename,
        raw_text_compressed=raw[:50000],
        parsed_json=parsed,
        status="PARSED",
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    log_event(db, user.tenant_id, user.id, "DOCUMENT_UPLOADED", "document", str(doc.id), metadata_json={"filename": file.filename})
    return ParseDocumentResponse(document_id=doc.id, status=doc.status, parsed_json=doc.parsed_json)


@router.get("/")
def list_documents(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return db.query(Document).filter(Document.tenant_id == user.tenant_id).order_by(Document.created_at.desc()).all()


@router.get("/{document_id:int}")
def get_document(document_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = db.query(Document).filter(Document.id == document_id, Document.tenant_id == user.tenant_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return {
        "id": doc.id,
        "filename": doc.filename,
        "status": doc.status,
        "parsed_json": doc.parsed_json,
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
    }
