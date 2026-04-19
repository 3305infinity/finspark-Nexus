import re

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.database import get_db
from core.security import create_access_token, hash_password, verify_password
from models.all_models import Tenant, User, UserRole
from schemas.common import LoginRequest, LoginResponse, SignupRequest

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = create_access_token(user_id=user.id, tenant_id=user.tenant_id, role=user.role.value)
    return LoginResponse(access_token=token, user_id=user.id, tenant_id=user.tenant_id, role=user.role.value)


@router.post("/signup", response_model=LoginResponse)
def signup(payload: SignupRequest, db: Session = Depends(get_db)):
    existing = db.query(User).filter(func.lower(User.email) == payload.email).first()
    if existing:
        # Idempotent signup behavior: if same credentials are supplied, treat as login.
        if verify_password(payload.password, existing.hashed_password):
            token = create_access_token(user_id=existing.id, tenant_id=existing.tenant_id, role=existing.role.value)
            return LoginResponse(access_token=token, user_id=existing.id, tenant_id=existing.tenant_id, role=existing.role.value)
        raise HTTPException(status_code=409, detail="Email already registered. Use login or correct password.")

    tenant_slug_base = re.sub(r"[^a-z0-9]+", "_", payload.tenant_name.strip().lower()).strip("_") or "tenant"
    tenant_slug = tenant_slug_base
    idx = 2
    while db.query(Tenant).filter(Tenant.slug == tenant_slug).first():
        tenant_slug = f"{tenant_slug_base}_{idx}"
        idx += 1

    role = payload.role if payload.role in {r.value for r in UserRole} else UserRole.admin.value
    tenant = Tenant(name=payload.tenant_name.strip(), slug=tenant_slug, plan="enterprise")
    db.add(tenant)
    db.flush()

    user = User(tenant_id=tenant.id, email=payload.email.strip().lower(), role=UserRole(role), hashed_password=hash_password(payload.password))
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(user_id=user.id, tenant_id=user.tenant_id, role=user.role.value)
    return LoginResponse(access_token=token, user_id=user.id, tenant_id=user.tenant_id, role=user.role.value)
