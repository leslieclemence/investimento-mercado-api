"""Rotas para consulta de cotações de Renda Variável via Yahoo Finance.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from loguru import logger

from investimentos_mercado.dependencies import get_current_user
from investimentos_mercado.services.cotacao import buscar_cotacao, invalidar_cache

router = APIRouter(prefix="/cotacao", tags=["cotacao"])


@router.get(
    "/{ticker}",
    summary="Cotação em tempo real de um ativo",
    responses={
        200: {"description": "Cotação obtida com sucesso"},
        401: {"description": "Não autorizado"},
        404: {"description": "Ativo não encontrado"},
        502: {"description": "Falha na API externa"},
    }
)
async def get_cotacao_individual(
    ticker: str,
    force: bool = Query(False, description="Ignorar cache e forçar atualização na rede"),
    actor: dict = Depends(get_current_user),
) -> dict:
    if force:
        invalidar_cache(ticker)
    try:
        return buscar_cotacao(ticker)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.exception("Erro ao buscar cotação para {}", ticker)
        raise HTTPException(
            status_code=502,
            detail=f"Erro ao consultar Yahoo Finance: {e}"
        )


@router.get(
    "",
    summary="Cotações em lote de múltiplos ativos",
    responses={
        200: {"description": "Lista de cotações obtida com sucesso"},
        400: {"description": "Parâmetros inválidos"},
        401: {"description": "Não autorizado"},
    }
)
async def get_cotacao_multipla(
    tickers: str = Query(..., description="Tickers separados por vírgula (ex: PETR4,VALE3,AAPL)"),
    force: bool = Query(False, description="Ignorar cache e forçar atualização"),
    actor: dict = Depends(get_current_user),
) -> list[dict]:
    lista = [t.strip() for t in tickers.split(",") if t.strip()]
    if not lista:
        raise HTTPException(status_code=400, detail="Informe ao menos um ticker")
    if len(lista) > 20:
        raise HTTPException(status_code=400, detail="Máximo de 20 tickers por requisição")

    resultados = []
    for t in lista:
        if force:
            invalidar_cache(t)
        try:
            resultados.append(buscar_cotacao(t))
        except Exception as e:
            resultados.append({"ticker": t.upper().strip(), "erro": str(e)})

    return resultados
