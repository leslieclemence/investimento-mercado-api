"""Configurações da Mercado API.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    cognito_issuer: str = "https://cognito-idp.sa-east-1.amazonaws.com/sa-east-1_Wu2BcAcg8"
    cognito_audience: str = "6cntsvt6296d4jpl6qerc1911q"
    allowed_client_ids: list[str] = ["6cntsvt6296d4jpl6qerc1911q"]
    s3_bucket: str = "investimentos-249848547777"
    s3_region: str = "sa-east-1"
    s3_profile: str | None = None

    @property
    def jwks_uri(self) -> str:
        base = self.cognito_issuer.rstrip("/")
        return f"{base}/.well-known/jwks.json"

    model_config = {"env_file": None}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
