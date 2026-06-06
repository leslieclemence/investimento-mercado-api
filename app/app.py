"""Instância FastAPI e registro de rotas para a Mercado API.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from investimentos_mercado.middlewares import (
    BODY_SIZE_LIMIT_BYTES,
    BodySizeLimitMiddleware,
    SecurityHeadersMiddleware,
)
from investimentos_mercado.rotas import indicadores, cotacao, tesouro, ptax


# Sem lifespan de pré-carga: em Lambda o handler usa lifespan="off" (nunca
# rodaria) e, nos testes, disparava I/O de rede real do Tesouro (suíte ~23s).
# O cache aquece preguiçosamente na primeira requisição de cada serviço.
app = FastAPI(
    title="Investimentos Mercado API",
    description="API de cotações, PTAX, CDI, inflações e Tesouro Direto com cache.",
    version="2.0.0",
    root_path="/investimento-mercado-api",
)

# Middlewares HTTP
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=6)
app.add_middleware(BodySizeLimitMiddleware, max_body_size=BODY_SIZE_LIMIT_BYTES)
app.add_middleware(SecurityHeadersMiddleware)

# Registro de roteadores
app.include_router(indicadores.router)
app.include_router(cotacao.router)
app.include_router(tesouro.router)
app.include_router(ptax.router)


@app.get("/health", summary="Endpoint de saúde")
async def health() -> JSONResponse:
    return JSONResponse({"status": "ok"})
