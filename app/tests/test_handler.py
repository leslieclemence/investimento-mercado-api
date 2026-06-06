"""Testes do entry point Lambda (Mangum) da Mercado API."""

from __future__ import annotations

from mangum import Mangum


def test_handler_e_instancia_mangum() -> None:
    from investimentos_mercado.handler import handler
    assert isinstance(handler, Mangum)
    assert callable(handler)


def _evento_http(method: str, path: str) -> dict:
    return {
        "version": "2.0",
        "rawPath": path,
        "rawQueryString": "",
        "headers": {"host": "x", "content-length": "0"},
        "requestContext": {
            "http": {"method": method, "path": path, "sourceIp": "127.0.0.1"},
            "stage": "$default",
        },
        "isBase64Encoded": False,
    }


def test_handler_health() -> None:
    from investimentos_mercado.handler import handler
    resp = handler(_evento_http("GET", "/health"), None)
    assert resp["statusCode"] == 200
    assert "ok" in resp["body"]


def test_handler_rota_sem_auth_retorna_403() -> None:
    from investimentos_mercado.handler import handler
    resp = handler(_evento_http("GET", "/tesouro/titulos"), None)
    assert resp["statusCode"] == 403
