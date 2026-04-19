from sqlalchemy.orm import Session

from core.security import hash_password
from models.all_models import Adapter, Tenant, User, UserRole


def _adapter_seed_rows() -> list[tuple]:
    """(adapter_id, name, versions, deprecated, description, input_fields, auth_types)."""
    return [
        ("experian_bureau", "Experian Bureau Check", ["v1", "v2", "v3"], ["v1"], "Credit bureau check", ["customer_id", "date_of_birth"], ["oauth2"]),
        ("cibil_score", "CIBIL Score Fetch", ["v1", "v2"], [], "CIBIL score and bureau enrichment", ["customer_id", "date_of_birth"], ["oauth2"]),
        ("karza_kyc", "Karza KYC", ["v1", "v2"], [], "KYC verification", ["pan", "name"], ["oauth2"]),
        ("idfy_kyc", "IDfy KYC", ["v1"], [], "KYC with fallback", ["pan", "name"], ["oauth2"]),
        ("gst_gov_api", "GST Lookup", ["v2", "v3"], ["v2"], "GST lookup", ["customer_id", "gstin"], ["oauth2"]),
        ("razorpay_pg", "Razorpay Gateway", ["v1", "v2"], [], "Payment gateway", ["customer_id", "amount"], ["oauth2"]),
        ("setu_openbanking", "Setu OpenBanking", ["v1"], [], "Bank statement fetch", ["customer_id"], ["oauth2"]),
        ("perfios_fraud", "Perfios Fraud", ["v1", "v2"], [], "Fraud detection", ["customer_id", "date_of_birth", "transaction_id"], ["oauth2"]),
        (
            "auth_identity",
            "Auth Identity Service",
            ["v1"],
            [],
            "Login register authentication JWT OAuth2 session management for users",
            ["user_id", "email", "customer_id"],
            ["oauth2", "api_key"],
        ),
        (
            "notify_dispatch",
            "Notification Gateway",
            ["v1"],
            [],
            "SMS email push notification alert messaging gateway",
            ["email", "phone_number", "customer_id"],
            ["oauth2", "api_key"],
        ),
        (
            "inventory_catalog",
            "Inventory Catalog",
            ["v1"],
            [],
            "Inventory stock SKU warehouse catalog product availability",
            ["sku", "quantity", "customer_id"],
            ["api_key"],
        ),
        (
            "scheduling_core",
            "Scheduling Core",
            ["v1"],
            [],
            "Appointment booking calendar time slot reservation scheduling",
            ["customer_id", "slot_time", "appointment_id"],
            ["oauth2", "api_key"],
        ),
    ]


def ensure_registry_adapters(db: Session) -> None:
    """Add adapters introduced after first DB init (idempotent)."""
    existing = {a.adapter_id for a in db.query(Adapter).all()}
    for aid, name, versions, deprecated, desc, input_fields, auth_types in _adapter_seed_rows():
        if aid in existing:
            continue
        db.add(
            Adapter(
                adapter_id=aid,
                name=name,
                service_category="fintech",
                description=desc,
                supported_versions=versions,
                deprecated_versions=deprecated,
                input_schema={"fields": input_fields},
                output_schema={"fields": ["score", "status"]},
                hooks_supported=["pre_request", "post_response", "on_error", "on_timeout"],
                default_config_template={"enabled": True, "auth_types": auth_types},
            )
        )
    db.commit()


def seed(db: Session) -> None:
    if db.query(Tenant).count() > 0:
        return
    hdfc = Tenant(name="HDFC Fintech", slug="hdfc_fintech", plan="enterprise")
    bajaj = Tenant(name="Bajaj Finance", slug="bajaj_finance", plan="enterprise")
    db.add_all([hdfc, bajaj])
    db.flush()
    db.add_all(
        [
            User(tenant_id=hdfc.id, email="admin@hdfc.com", role=UserRole.admin, hashed_password=hash_password("admin123")),
            User(
                tenant_id=bajaj.id, email="analyst@bajaj.com", role=UserRole.analyst, hashed_password=hash_password("admin123")
            ),
        ]
    )
    for aid, name, versions, deprecated, desc, input_fields, auth_types in _adapter_seed_rows():
        db.add(
            Adapter(
                adapter_id=aid,
                name=name,
                service_category="fintech",
                description=desc,
                supported_versions=versions,
                deprecated_versions=deprecated,
                input_schema={"fields": input_fields},
                output_schema={"fields": ["score", "status"]},
                hooks_supported=["pre_request", "post_response", "on_error", "on_timeout"],
                default_config_template={"enabled": True, "auth_types": auth_types},
            )
        )
    db.commit()
