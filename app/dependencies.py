"""Dependency FastAPI para autenticação JWT na Mercado API.
"""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.security.utils import get_authorization_scheme_param

from investimentos_mercado.auth import extract_actor, validate_token
from investimentos_mercado.config import get_settings


class _Bearer403(HTTPBearer):
    """HTTPBearer que retorna 403 (em vez de 401) quando o header está ausente."""

    async def __call__(self, request: Request) -> HTTPAuthorizationCredentials | None:
        authorization = request.headers.get("Authorization")
        scheme, credentials = get_authorization_scheme_param(authorization)
        if not (authorization and scheme and credentials) or scheme.lower() != "bearer":
            if self.auto_error:
                raise HTTPException(status_code=403, detail="Not authenticated")
            return None
        return HTTPAuthorizationCredentials(scheme=scheme, credentials=credentials)


_bearer = _Bearer403()


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
) -> dict:
    """Valida o Bearer token e retorna o actor autenticado."""
    settings = get_settings()
    
    ip = "127.0.0.1"
    if request.client:
        ip = request.client.host

    allowed_client_ids = settings.allowed_client_ids
    if not allowed_client_ids:
        allowed_client_ids = [settings.cognito_audience]

    try:
        claims = validate_token(
            credentials.credentials,
            jwks_uri=settings.jwks_uri,
            expected_issuer=settings.cognito_issuer,
            allowed_client_ids=allowed_client_ids,
        )
        actor = extract_actor(claims)

        # Registro de log de auditoria JSON
        import json
        import sys
        from datetime import datetime, timezone

        scopes = sorted(list(actor.get("client_scopes", set())))
        audit_record = {
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "ip": ip,
            "actor_id": actor["actor_id"],
            "client_id": actor["client_id"],
            "app_id": actor["app_id"],
            "tenant_id": actor["tenant_id"],
            "is_admin": actor["is_admin"],
            "is_developer": actor["is_developer"],
            "scopes": scopes,
        }
        print(json.dumps(audit_record), file=sys.stdout, flush=True)

        return actor
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=f"Token inválido: {exc}")
