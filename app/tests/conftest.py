"""Fixtures globais compartilhadas por todos os testes do investimentos_mercado.
"""

from __future__ import annotations

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from investimentos_mercado.tests.helpers import (
    AUDIENCE,
    ISSUER,
    KID,
    MOCK_ACTOR,
    int_to_base64url,
    make_token,
)

@pytest.fixture(scope="session")
def rsa_key_pair() -> tuple[bytes, dict]:
    """Gera par RSA 2048 bits uma vez por sessão de testes."""
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_numbers = private_key.public_key().public_numbers()
    public_jwk = {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": KID,
        "n": int_to_base64url(pub_numbers.n),
        "e": int_to_base64url(pub_numbers.e),
    }
    return private_pem, public_jwk

@pytest.fixture
def valid_token(rsa_key_pair: tuple[bytes, dict]) -> str:
    """Token JWT válido assinado com a chave privada RSA de teste."""
    private_pem, _ = rsa_key_pair
    return make_token(private_pem)

@pytest.fixture
def expired_token(rsa_key_pair: tuple[bytes, dict]) -> str:
    """Token JWT expirado."""
    private_pem, _ = rsa_key_pair
    return make_token(private_pem, exp_delta=-60)

@pytest.fixture
def public_jwk(rsa_key_pair: tuple[bytes, dict]) -> dict:
    """Dict JWK da chave pública RSA de teste."""
    _, jwk = rsa_key_pair
    return jwk

@pytest.fixture(autouse=True)
def isolated_jwks_file(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """Evita que o jwks.json real interfira nos testes."""
    import investimentos_mercado.auth as auth_mod

    auth_mod.clear_jwks_cache()
    monkeypatch.setattr(auth_mod, "_JWKS_FILE_PATH", tmp_path / "jwks.json")
    yield
    auth_mod.clear_jwks_cache()

@pytest.fixture
def mock_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Seta todas as variáveis de ambiente."""
    monkeypatch.setenv("COGNITO_ISSUER", ISSUER)
    monkeypatch.setenv("COGNITO_AUDIENCE", AUDIENCE)

@pytest.fixture
def client(mock_env: None) -> TestClient:
    """TestClient com autenticação mockada (injeta MOCK_ACTOR)."""
    from investimentos_mercado.app import app
    from investimentos_mercado.dependencies import get_current_user

    app.dependency_overrides[get_current_user] = lambda: MOCK_ACTOR
    with TestClient(app, raise_server_exceptions=True) as c:
        yield c
    app.dependency_overrides.clear()

@pytest.fixture
def client_real_auth(mock_env: None) -> TestClient:
    """TestClient com autenticação real (exige validação JWT real)."""
    from investimentos_mercado.app import app

    app.dependency_overrides.clear()
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
