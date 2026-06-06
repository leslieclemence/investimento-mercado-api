"""Rotas para consulta de PTAX USD/BRL.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from loguru import logger

from investimentos_mercado.dependencies import get_current_user
from investimentos_mercado.services.indicadores import indicadores

router = APIRouter(prefix="/ptax", tags=["ptax"])


@router.get(
    "",
    summary="Cotação do dólar PTAX para uma competência",
    responses={
        200: {"description": "Cotação obtida com sucesso"},
        401: {"description": "Não autorizado"},
        404: {"description": "Cotação não encontrada para o mês solicitado"},
        500: {"description": "Erro interno do servidor"},
    }
)
async def get_ptax(
    ano_mes: str = Query(..., pattern=r"^\d{4}-\d{2}$", description="Mês de competência (YYYY-MM)"),
    actor: dict = Depends(get_current_user),
) -> dict:
    try:
        svc = indicadores.get("dolar")
        if not svc:
            raise HTTPException(status_code=500, detail="Serviço de dólar indisponível")

        ano = int(ano_mes[:4])
        # Garante o carregamento dos dados daquele ano para povoar o cache
        await svc.get_dados(ano)

        cotacao = svc.get_cotacao_na_data(ano_mes)
        if cotacao is None:
            raise HTTPException(
                status_code=404,
                detail=f"Cotação PTAX não localizada para {ano_mes}"
            )

        return {
            "ano_mes": ano_mes,
            "cotacao": cotacao,
            "moeda": "USD",
            "fonte": "PTAX Venda Fechamento"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Erro ao buscar PTAX para {}", ano_mes)
        raise HTTPException(status_code=500, detail=str(e))
