"""Rotas para consulta de preços e taxas do Tesouro Direto.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query
from loguru import logger

from investimentos_mercado.dependencies import get_current_user
from investimentos_mercado.services import tesouro as tesouro_svc

router = APIRouter(prefix="/tesouro", tags=["tesouro"])


@router.get(
    "/titulos",
    summary="Listar todos os títulos do Tesouro Direto ativos",
    responses={
        200: {"description": "Lista de títulos obtida com sucesso"},
        401: {"description": "Não autorizado"},
        500: {"description": "Erro interno do servidor"},
    }
)
async def get_tesouro_titulos(
    actor: dict = Depends(get_current_user),
) -> list[dict]:
    try:
        titulos = await asyncio.to_thread(tesouro_svc.listar_titulos_disponiveis)
        return titulos
    except Exception as e:
        logger.exception("Erro ao listar títulos do tesouro")
        raise HTTPException(status_code=500, detail=str(e))


@router.get(
    "/panorama",
    summary="Panorama de cotações de um título do Tesouro",
    responses={
        200: {"description": "Panorama do título obtido com sucesso"},
        401: {"description": "Não autorizado"},
        404: {"description": "Título não encontrado"},
        500: {"description": "Erro interno do servidor"},
    }
)
async def get_tesouro_panorama(
    nome: str = Query(..., description="Nome do título (ex: 'Tesouro IPCA+ 2035' ou 'NTNB PRINC AGO/2050')"),
    periodo: str = Query(default="1y", description="Período: 1m | 3m | 6m | 1y | 2y | 5y | max"),
    actor: dict = Depends(get_current_user),
) -> dict:
    try:
        panorama = await asyncio.to_thread(tesouro_svc.buscar_panorama_tesouro, nome, periodo)
        if not panorama:
            raise HTTPException(
                status_code=404,
                detail=f"Título '{nome}' não localizado no Tesouro Direto"
            )
        return panorama
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Erro ao buscar panorama do tesouro '{}'", nome)
        raise HTTPException(status_code=500, detail=str(e))
