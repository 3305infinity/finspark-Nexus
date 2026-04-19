from pydantic import BaseModel, Field, field_validator

_VALID_ROLES = frozenset({"admin", "analyst", "readonly"})


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()


class SignupRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    tenant_name: str = Field(min_length=1, max_length=200)
    role: str = "admin"

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()

    @field_validator("tenant_name")
    @classmethod
    def normalize_tenant_name(cls, v: str) -> str:
        t = v.strip()
        if not t:
            raise ValueError("tenant_name cannot be empty")
        return t

    @field_validator("role")
    @classmethod
    def normalize_role(cls, v: str) -> str:
        r = (v or "admin").strip().lower()
        if r not in _VALID_ROLES:
            return "admin"
        return r


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: int
    tenant_id: int
    role: str


class ParseDocumentResponse(BaseModel):
    document_id: int
    status: str
    parsed_json: dict
