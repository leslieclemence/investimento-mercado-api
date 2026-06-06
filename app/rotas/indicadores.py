"""Rotas para consulta de indicadores econômicos (CDI, IPCA, IGP-M, etc.).
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from loguru import logger

from investimentos_mercado.dependencies import get_current_user
from investimentos_mercado.services.indicadores import (
    carregar_todos,
    indicadores,
    listar_indicadores,
)

router = APIRouter(prefix="/indicadores", tags=["indicadores"])


@router.get(
    "",
    summary="Carregar todos os indicadores econômicos do ano",
    responses={
        200: {"description": "Indicadores carregados com sucesso"},
        401: {"description": "Não autorizado"},
        500: {"description": "Erro interno do servidor"},
    }
)
async def get_indicadores_todos(
    ano: int = Query(default=None, description="Ano de referência (padrão: ano corrente)"),
    actor: dict = Depends(get_current_user),
) -> dict:
    try:
        ano = ano or date.today().year
        resultados = await carregar_todos(ano)

        # Remove campos brutos de auditoria pesada para o tráfego HTTP
        retorno = {}
        for ind_id, dados in resultados.items():
            retorno[ind_id] = {
                k: v for k, v in dados.items()
                if k not in ("_raw", "serie_diaria")
            }
        return retorno
    except Exception as e:
        logger.exception("Erro ao carregar todos os indicadores")
        raise HTTPException(status_code=500, detail=str(e))


@router.get(
    "/taxas-atuais",
    summary="Taxas anualizadas ou acumuladas atuais",
    responses={
        200: {"description": "Taxas obtidas com sucesso"},
        401: {"description": "Não autorizado"},
    }
)
async def get_taxas_atuais(
    actor: dict = Depends(get_current_user),
) -> dict[str, float | None]:
    """Retorna taxas anuais do CDI e acumuladas nos últimos 12 meses para IPCA, IGP-M e IPCA-15."""
    ano = date.today().year
    resultado = {}
    for ind_id in ["cdi", "ipca", "igpm", "ipca15"]:
        if ind_id not in indicadores:
            continue
        try:
            dados = await indicadores[ind_id].get_dados(ano)
            taxa = dados.get("taxa_anualizada")
            if taxa is None:
                taxa = dados.get("acumulado_ano")
            resultado[ind_id] = taxa
        except Exception as e:
            logger.warning("⚠️ Falha ao obter taxa atual de {}: {}", ind_id, e)
            resultado[ind_id] = None
    return resultado


@router.get(
    "/{indicador_id}",
    summary="Carregar dados de um indicador específico",
    responses={
        200: {"description": "Dados obtidos com sucesso"},
        401: {"description": "Não autorizado"},
        404: {"description": "Indicador não encontrado"},
        500: {"description": "Erro interno do servidor"},
    }
)
async def get_indicador_individual(
    indicador_id: str,
    ano: int = Query(default=None, description="Ano de referência"),
    actor: dict = Depends(get_current_user),
) -> dict:
    if indicador_id not in indicadores:
        raise HTTPException(status_code=404, detail=f"Indicador '{indicador_id}' não encontrado")

    try:
        ano = ano or date.today().year
        dados = await indicadores[indicador_id].get_dados(ano)
        retorno = {k: v for k, v in dados.items() if k not in ("_raw", "serie_diaria")}
        return retorno
    except Exception as e:
        logger.exception("Erro ao obter dados do indicador {}", indicador_id)
        raise HTTPException(status_code=500, detail=str(e))
