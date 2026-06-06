"""Constantes e funções utilitárias compartilhadas pelos testes da mercado_api.
"""

from __future__ import annotations

import base64
import time
from typing import Any

from jose import jwt as jose_jwt

ISSUER = "https://cognito-idp.sa-east-1.amazonaws.com/sa-east-1_Wu2BcAcg8"
AUDIENCE = "6cntsvt6296d4jpl6qerc1911q"
JWKS_URI = f"{ISSUER}/.well-known/jwks.json"
KID = "test-key-003"

MOCK_ACTOR: dict[str, Any] = {
    "actor_id": "user-test-123",
    "app_id": "investimentos-pessoal-v2",
    "tenant_id": "tenant-test",
    "roles": ["LEITOR"],
    "is_admin": False,
    "mfa_verified": False,
}

def make_token(
    private_pem: bytes,
    *,
    exp_delta: int = 3600,
    iss: str = ISSUER,
    aud: str = AUDIENCE,
    token_use: str = "access",
    sub: str = "sub-user-test",
    client_id: str | None = None,
    scope: str = "evs_api:read evs_api:write",
    extra: dict[str, Any] | None = None,
) -> str:
    """Cria um JWT de teste assinado com a chave privada RSA."""
    if client_id is None:
        client_id = aud

    claims: dict[str, Any] = {
        "iss": iss,
        "aud": aud,
        "sub": sub,
        "client_id": client_id,
        "scope": scope,
        "token_use": token_use,
        "exp": int(time.time()) + exp_delta,
        "iat": int(time.time()),
        "custom:user_id": "user-test-123",
        "custom:app_id": "investimentos-pessoal-v2",
        "custom:tenant_id": "tenant-test",
        "custom:roles": "LEITOR",
        "custom:is_admin": "false",
        "mfa_verified": False,
    }
    if extra:
        claims.update(extra)
    return jose_jwt.encode(claims, private_pem, algorithm="RS256", headers={"kid": KID})

def int_to_base64url(n: int) -> str:
    """Converte inteiro grande para base64url sem padding."""
    byte_length = (n.bit_length() + 7) // 8
    return base64.urlsafe_b64encode(n.to_bytes(byte_length, "big")).rstrip(b"=").decode()
