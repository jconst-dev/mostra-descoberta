"""Typed configuration read from environment variables (prefix ``MD_``)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MD_", env_file=".env", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+psycopg://mostra:mostra@localhost:5432/mostra"
    log_level: str = "INFO"
    # Per process: keep workers * (pool + overflow) below PostgreSQL max_connections.
    db_pool_size: int = Field(default=5, ge=1, le=100)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    # Public address printed in QR codes (cards, posters, team links).
    public_base_url: str = "http://localhost:8000"

    # Comma-separated lists
    allowed_hosts: str = "localhost,127.0.0.1"
    cors_origins: str = ""
    # Built frontend (frontend/dist) served same-origin; empty disables it (e.g. dev with the Vite proxy).
    static_dir: str = ""

    session_ttl_minutes: int = Field(default=12 * 60, ge=5)
    visitor_session_ttl_days: int = Field(default=3, ge=1)
    cookie_secure: bool = False
    max_body_bytes: int = Field(default=64 * 1024, ge=1024)

    login_rate_limit: int = Field(default=10, ge=1)  # attempts per window per key
    login_rate_window_seconds: int = Field(default=300, ge=10)

    @model_validator(mode="after")
    def _production_guards(self) -> Settings:
        if self.environment == "production":
            if not self.cookie_secure:
                raise ValueError("MD_COOKIE_SECURE must be true in production")
            if "*" in self.allowed_host_list:
                raise ValueError("MD_ALLOWED_HOSTS must not contain '*' in production")
            if "mostra:mostra@" in self.database_url:
                raise ValueError("MD_DATABASE_URL uses the sample password; set a real one in production")
            if not self.public_base_url.startswith("https://"):
                raise ValueError("MD_PUBLIC_BASE_URL must use https in production (QR codes point to it)")
        return self

    @property
    def allowed_host_list(self) -> list[str]:
        return [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
