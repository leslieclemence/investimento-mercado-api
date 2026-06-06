"""Testes para os endpoints da mercado_api.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

_AUTH = {"Authorization": "Bearer token-ignorado-pelo-override"}


def test_health(client: TestClient) -> None:
    """Valida o endpoint de health check."""
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_routes_require_authentication(client_real_auth: TestClient) -> None:
    """Verifica que as rotas da Mercado API exigem autenticação."""
    assert client_real_auth.get("/indicadores").status_code == 403
    assert client_real_auth.get("/indicadores/taxas-atuais").status_code == 403
    assert client_real_auth.get("/cotacao?tickers=PETR4").status_code == 403
    assert client_real_auth.get("/tesouro/titulos").status_code == 403
    assert client_real_auth.get("/ptax?ano_mes=2026-06").status_code == 403


def test_indicadores_todos(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Valida o endpoint de todos os indicadores."""
    async def mock_carregar(*args, **kwargs):
        return {
            "cdi": {"ano": 2026, "cdi_anualizado": 10.5, "_raw": "dummy"},
            "ipca": {"ano": 2026, "acumulado_ano": 4.2}
        }
    monkeypatch.setattr("investimentos_mercado.rotas.indicadores.carregar_todos", mock_carregar)

    resp = client.get("/indicadores", headers=_AUTH)
    assert resp.status_code == 200
    res = resp.json()
    assert "cdi" in res
    assert "ipca" in res
    # Deve ocultar a chave pesada _raw
    assert "_raw" not in res["cdi"]


def test_indicadores_taxas_atuais(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Valida o endpoint das taxas atuais dos indexadores."""
    class MockIndicador:
        async def get_dados(self, ano):
            return {"taxa_anualizada": 11.2, "acumulado_ano": 4.5}

    from investimentos_mercado.services.indicadores import indicadores
    monkeypatch.setitem(indicadores, "cdi", MockIndicador())
    monkeypatch.setitem(indicadores, "ipca", MockIndicador())
    monkeypatch.setitem(indicadores, "igpm", MockIndicador())
    monkeypatch.setitem(indicadores, "ipca15", MockIndicador())

    resp = client.get("/indicadores/taxas-atuais", headers=_AUTH)
    assert resp.status_code == 200
    res = resp.json()
    assert res["cdi"] == 11.2
    assert res["ipca"] == 11.2


def test_cotacao_individual(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Valida cotação individual de ativo."""
    monkeypatch.setattr(
        "investimentos_mercado.rotas.cotacao.buscar_cotacao",
        lambda ticker: {"ticker": ticker.upper(), "preco_atual": 35.5, "moeda": "BRL"}
    )
    resp = client.get("/cotacao/PETR4", headers=_AUTH)
    assert resp.status_code == 200
    assert resp.json()["ticker"] == "PETR4"
    assert resp.json()["preco_atual"] == 35.5


def test_cotacao_multipla(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Valida cotações em lote."""
    monkeypatch.setattr(
        "investimentos_mercado.rotas.cotacao.buscar_cotacao",
        lambda ticker: {"ticker": ticker.upper(), "preco_atual": 35.5}
    )
    resp = client.get("/cotacao?tickers=PETR4,VALE3", headers=_AUTH)
    assert resp.status_code == 200
    res = resp.json()
    assert len(res) == 2
    assert res[0]["ticker"] == "PETR4"
    assert res[1]["ticker"] == "VALE3"


def test_tesouro_titulos(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Valida listagem de títulos públicos do Tesouro."""
    monkeypatch.setattr(
        "investimentos_mercado.services.tesouro.listar_titulos_disponiveis",
        lambda: [{"tipo_td": "Tesouro Selic", "vencimento": "2029-03-01", "pu_venda": 14000.0}]
    )
    resp = client.get("/tesouro/titulos", headers=_AUTH)
    assert resp.status_code == 200
    assert len(resp.json()) == 1
    assert resp.json()[0]["tipo_td"] == "Tesouro Selic"


def test_tesouro_panorama(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Valida busca do panorama histórico do Tesouro."""
    monkeypatch.setattr(
        "investimentos_mercado.services.tesouro.buscar_panorama_tesouro",
        lambda nome, periodo: {"nome": nome, "pu_atual": 14000.0}
    )
    resp = client.get("/tesouro/panorama?nome=Tesouro Selic 2029", headers=_AUTH)
    assert resp.status_code == 200
    assert resp.json()["pu_atual"] == 14000.0


def test_ptax(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Valida consulta PTAX do Dólar por competência."""
    class MockDolar:
        async def get_dados(self, ano):
            return {}
        def get_cotacao_na_data(self, ano_mes):
            return 5.25

    from investimentos_mercado.services.indicadores import indicadores
    monkeypatch.setitem(indicadores, "dolar", MockDolar())

    resp = client.get("/ptax?ano_mes=2026-05", headers=_AUTH)
    assert resp.status_code == 200
    res = resp.json()
    assert res["cotacao"] == 5.25
    assert res["moeda"] == "USD"
