import httpx

from core.config import settings

_MEM_VAULT: dict[str, str] = {}


def store_secret(tenant_slug: str, service: str, key_name: str, value: str) -> str:
    vault_key = f"{tenant_slug}/{service}/{key_name}"
    try:
        with httpx.Client(timeout=10) as client:
            client.post(
                f"{settings.VAULT_URL}/vault/store",
                json={"key": vault_key, "value": value},
            ).raise_for_status()
    except Exception:
        # Hackathon-safe fallback: keep secrets in-memory so config generation
        # and demo flows don't hard-fail when Vault is unreachable.
        _MEM_VAULT[vault_key] = value
    return f"vault://{vault_key}"


def retrieve_secret(vault_ref: str) -> str:
    key = vault_ref.replace("vault://", "")
    try:
        with httpx.Client(timeout=10) as client:
            res = client.post(f"{settings.VAULT_URL}/vault/retrieve", json={"key": key})
            res.raise_for_status()
            return res.json()["value"]
    except Exception:
        # In-memory fallback.
        if key in _MEM_VAULT:
            return _MEM_VAULT[key]
        raise
