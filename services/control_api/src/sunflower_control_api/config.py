"""Environment-driven settings for the Sunflower control plane."""

from __future__ import annotations

import os

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_database_url() -> str:
    # Vercel's deployment directory is read-only; /tmp is writable for stateless smoke runs.
    if os.getenv("VERCEL"):
        return "sqlite:////tmp/sunflower.db"
    return "sqlite:///./sunflower_data/sunflower.db"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    database_url: str = Field(
        default_factory=_default_database_url,
        validation_alias=AliasChoices("DATABASE_URL", "database_url"),
    )
    jwt_secret: str = Field(
        default="dev-only-change-me-jwt-secret-key-32b",
        validation_alias=AliasChoices("SUNFLOWER_JWT_SECRET", "jwt_secret"),
    )
    jwt_ttl_seconds: int = Field(
        default=86_400,
        validation_alias=AliasChoices("SUNFLOWER_JWT_TTL_SECONDS", "jwt_ttl_seconds"),
    )
    pairing_code: str = Field(
        default="sunflower-dev-pair",
        validation_alias=AliasChoices("SUNFLOWER_PAIRING_CODE", "pairing_code"),
    )
    pairing_challenge_ttl_seconds: int = Field(
        default=300,
        validation_alias=AliasChoices(
            "SUNFLOWER_PAIRING_CHALLENGE_TTL_SECONDS", "pairing_challenge_ttl_seconds"
        ),
    )
    livekit_url: str = Field(
        default="",
        validation_alias=AliasChoices("LIVEKIT_URL", "livekit_url"),
    )
    livekit_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("LIVEKIT_API_KEY", "livekit_api_key"),
    )
    livekit_api_secret: str = Field(
        default="",
        validation_alias=AliasChoices("LIVEKIT_API_SECRET", "livekit_api_secret"),
    )
    livekit_token_ttl_seconds: int = Field(
        default=3600,
        validation_alias=AliasChoices(
            "SUNFLOWER_LIVEKIT_TOKEN_TTL_SECONDS", "livekit_token_ttl_seconds"
        ),
    )

    @classmethod
    def from_env(cls) -> Settings:
        return cls()
