"""Validação JWT Cognito e extração de actor para a Mercado API.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import httpx
from jose import JWTError
from jose import jwk as jose_jwk
from jose import jwt
from loguru import logger

logger.disable(__name__)

_CACHE_TTL: float = 300.0  # segundos
_DEFAULT_JWKS_FILE_PATH = Path(__file__).with_name("jwks.json")
_JWKS_FILE_PATH = Path(
    os.environ.get("INVESTIMENTOS_MERCADO_JWKS_FILE", str(_DEFAULT_JWKS_FILE_PATH))
)
_jwks_cache: dict | None = None
_jwks_fetched_at: float = 0.0
_cached_with_fn: object = None
_jwks_source: str | None = None


def _fetch_jwks(jwks_uri: str) -> dict:  # pragma: no cover
    """Busca JWKS via HTTP sem cache."""
    with httpx.Client(timeout=10.0) as client:
        resp = client.get(jwks_uri)
        resp.raise_for_status()
        return resp.json()


def _valid_jwks(jwks: Any) -> bool:
    return (
        isinstance(jwks, dict)
        and isinstance(jwks.get("keys"), list)
        and bool(jwks["keys"])
    )


def _load_jwks_from_file() -> dict | None:
    """Carrega JWKS empacotado, se existir."""
    if not _JWKS_FILE_PATH.exists():
        return None

    try:
        jwks = json.loads(_JWKS_FILE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Ignoring invalid local JWKS file {}: {}", _JWKS_FILE_PATH, exc)
        return None

    if not _valid_jwks(jwks):
        logger.warning("Ignoring local JWKS file without keys: {}", _JWKS_FILE_PATH)
        return None

    logger.debug("Loaded JWKS from local file {}", _JWKS_FILE_PATH)
    return jwks


def _set_jwks_cache(jwks: dict, *, source: str) -> dict:
    """Atualiza o cache em memória da execução atual."""
    global _jwks_cache, _jwks_fetched_at, _cached_with_fn, _jwks_source

    _jwks_cache = jwks
    _jwks_fetched_at = time.monotonic()
    _cached_with_fn = _fetch_jwks
    _jwks_source = source
    return _jwks_cache


def _refresh_jwks(jwks_uri: str) -> dict:
    """Busca JWKS e atualiza o cache em memória."""
    global _jwks_cache, _jwks_source

    previous_cache = _jwks_cache
    previous_source = _jwks_source
    try:
        jwks = _fetch_jwks(jwks_uri)
        if not _valid_jwks(jwks):
            raise ValueError("JWKS response does not contain keys")
        return _set_jwks_cache(jwks, source="http")
    except Exception as exc:
        _jwks_cache = previous_cache
        _jwks_source = previous_source
        raise ValueError(f"Cannot fetch JWKS: {exc}") from exc


def _get_jwks_cached(jwks_uri: str, *, force_refresh: bool = False) -> dict:
    """Retorna JWKS do cache, do arquivo local ou busca via HTTP."""
    global _jwks_cache, _jwks_fetched_at, _cached_with_fn

    current_fn = _fetch_jwks
    now = time.monotonic()

    if force_refresh:
        return _refresh_jwks(jwks_uri)

    if _jwks_cache is None or current_fn is not _cached_with_fn:
        local_jwks = _load_jwks_from_file()
        if local_jwks is not None:
            return _set_jwks_cache(local_jwks, source="file")
        return _refresh_jwks(jwks_uri)

    if _jwks_source == "http" and (now - _jwks_fetched_at) >= _CACHE_TTL:
        return _refresh_jwks(jwks_uri)

    return _jwks_cache


def clear_jwks_cache() -> None:
    """Reseta o cache JWKS."""
    global _jwks_cache, _jwks_fetched_at, _cached_with_fn, _jwks_source
    _jwks_cache = None
    _jwks_fetched_at = 0.0
    _cached_with_fn = None
    _jwks_source = None


def validate_token(
    token: str,
    jwks_uri: str,
    expected_issuer: str,
    allowed_client_ids: list[str] | None = None,
    **kwargs: Any,
) -> dict:
    """Valida AccessToken JWT Cognito e retorna as claims."""
    if allowed_client_ids is None:
        allowed_client_ids = kwargs.get("expected_audiences") or []

    try:
        header = jwt.get_unverified_header(token)
    except JWTError as exc:
        raise ValueError(str(exc)) from exc

    jwks = _get_jwks_cached(jwks_uri)
    keys = jwks.get("keys", [])

    kid = header.get("kid")
    if kid:
        matching = [k for k in keys if k.get("kid") == kid]
        if not matching:
            jwks = _get_jwks_cached(jwks_uri, force_refresh=True)
            keys = jwks.get("keys", [])
            matching = [k for k in keys if k.get("kid") == kid]
        if not matching:
            raise ValueError(f"No matching key found in JWKS for kid={kid!r}")
    else:
        matching = keys
        if not matching:
            raise ValueError("No keys available in JWKS")

    claims = None
    last_error: Exception | None = None
    for jwk_data in matching:
        try:
            public_key = jose_jwk.construct(jwk_data)
            claims = jwt.decode(
                token,
                public_key,
                algorithms=["RS256", "ES256"],
                issuer=expected_issuer,
                options={"verify_exp": True, "verify_aud": False},
            )
            break
        except (JWTError, ValueError) as exc:
            last_error = exc

    if not claims:
        raise ValueError(f"Assinatura do JWT invalida ou expirada: {last_error}")

    if claims.get("token_use") != "access":
        raise ValueError("IdToken rejeitado; use estritamente AccessToken")

    client_id = claims.get("client_id")
    if not client_id:
        raise ValueError("Token nao possui claim 'client_id' obrigatoria")

    groups = claims.get("cognito:groups", [])
    if not isinstance(groups, list):
        groups = [groups] if groups is not None else []

    is_privileged = any(g in ("admin", "developer") for g in groups)
    if not is_privileged and client_id not in allowed_client_ids:
        raise ValueError(f"client_id {client_id!r} nao autorizado para esta rota/app")

    logger.debug("Token validated for sub={}", claims.get("sub"))
    return claims


def extract_actor(claims: dict[str, Any]) -> dict[str, Any]:
    """Extrai o contexto do ator."""
    sub = claims.get("sub", "")
    client_id = claims.get("client_id", "")
    scope_str = claims.get("scope") or ""
    client_scopes = set(scope_str.split(" ")) - {""}

    groups = claims.get("cognito:groups", [])
    if not isinstance(groups, list):
        groups = [groups] if groups is not None else []

    app_permissions: dict[str, set[str]] = {}
    for g in groups:
        if isinstance(g, str) and g.startswith("app:"):
            parts = g.split(":")
            if len(parts) >= 2:
                app_id_part = parts[1]
                role = parts[2] if len(parts) >= 3 else "all"
                app_permissions.setdefault(app_id_part, set()).add(role)

    is_developer = "developer" in groups
    is_admin = is_developer or "admin" in groups or str(claims.get("custom:is_admin")).lower() == "true"

    tenant_group = next((g.split(":")[1] for g in groups if isinstance(g, str) and g.startswith("tenant:")), None)
    tenant_id = tenant_group if tenant_group else (claims.get("custom:tenant_id") or sub)

    app_id = claims.get("custom:app_id")
    if not app_id and app_permissions:
        app_id = list(app_permissions.keys())[0]
    if not app_id:
        app_id = "investimentos-pessoal-v2"

    raw_roles = claims.get("custom:roles")
    roles = _parse_roles(raw_roles)
    for app_id_key, roles_set in app_permissions.items():
        for r in roles_set:
            if r not in roles:
                roles.append(r)

    mfa_verified = _parse_mfa(claims.get("mfa_verified"))

    return {
        "actor_id": claims.get("custom:user_id") or sub,
        "client_id": client_id,
        "client_scopes": client_scopes,
        "is_admin": is_admin,
        "is_developer": is_developer,
        "tenant_from_group": tenant_group,
        "app_permissions": app_permissions,
        "app_id": app_id,
        "tenant_id": tenant_id,
        "roles": roles,
        "mfa_verified": mfa_verified,
    }


def _parse_roles(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str):
        stripped = raw.strip()
        if stripped.startswith("["):
            try:
                return json.loads(stripped)
            except json.JSONDecodeError:
                pass
        return [r.strip() for r in stripped.split(",") if r.strip()]
    return []


def _parse_mfa(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw.lower() == "true"
    return bool(raw)
