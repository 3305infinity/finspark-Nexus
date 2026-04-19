from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql+psycopg2://finspark:finspark@localhost:5432/finspark"
    REDIS_URL: str = "redis://localhost:6379/0"
    JWT_SECRET: str = "change-me"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRES_MINUTES: int = 120
    VAULT_URL: str = "http://localhost:8001"
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-1.5-flash"
    AI_MODE: str = "fallback"
    # Comma-separated origins, or "*" for all (dev). With "*", FastAPI uses allow_credentials=False.
    CORS_ORIGINS: str = "*"


settings = Settings()
