"""cotacao.py — Serviço de cotação em tempo real via Yahoo Finance.
"""

from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any

import yfinance as yf
from loguru import logger

_CACHE: dict[str, dict] = {}
_CACHE_TTL = 15 * 60

_B3_PATTERN = re.compile(r"^[A-Z]{4}\d{1,2}$")


def _detectar_ticker_yahoo(ticker: str) -> tuple[str, str]:
    """Retorna (ticker_yahoo, mercado)."""
    ticker = ticker.upper().strip()

    if "." in ticker:
        mercado = "B3" if ticker.endswith(".SA") else "Internacional"
        return ticker, mercado

    if _B3_PATTERN.match(ticker):
        return f"{ticker}.SA", "B3"

    return ticker, "Internacional"


def _cache_valido(ticker_yahoo: str) -> dict | None:
    entry = _CACHE.get(ticker_yahoo)
    if entry and (time.time() - entry["_ts"]) < _CACHE_TTL:
        return entry
    return None


def _buscar_yahoo(ticker_yahoo: str) -> dict[str, Any]:
    """Consulta o Yahoo Finance."""
    t = yf.Ticker(ticker_yahoo)
    fi = t.fast_info

    preco = fi.last_price
    data_referencia = None

    try:
        hist_ref = t.history(period="7d", interval="1d")
        if not hist_ref.empty:
            idx_ultimo = hist_ref.index[-1]
            data_referencia = idx_ultimo.strftime("%Y-%m-%d")
    except Exception:
        hist_ref = None

    if preco is None:
        hist = t.history(period="2d")
        if hist.empty:
            raise ValueError(f"Ticker '{ticker_yahoo}' não encontrado ou sem dados")
        preco = float(hist["Close"].iloc[-1])

    fechamento_anterior = fi.previous_close
    abertura = fi.open
    minimo_dia = fi.day_low
    maximo_dia = fi.day_high
    volume = fi.three_month_average_volume

    variacao_abs = None
    variacao_pct = None
    if (fechamento_anterior is None) and hist_ref is not None and not hist_ref.empty and len(hist_ref) >= 2:
        fechamento_anterior = float(hist_ref["Close"].iloc[-2])

    if preco is not None and fechamento_anterior:
        variacao_abs = round(preco - fechamento_anterior, 4)
        variacao_pct = round((variacao_abs / fechamento_anterior) * 100, 4)

    nome = None
    try:
        info = t.info
        nome = info.get("longName") or info.get("shortName")
    except Exception:
        pass

    return {
        "preco_atual": round(float(preco), 4) if preco is not None else None,
        "moeda": fi.currency or "USD",
        "nome": nome,
        "data_referencia": data_referencia,
        "variacao_dia": variacao_abs,
        "variacao_dia_pct": variacao_pct,
        "abertura": round(float(abertura), 4) if abertura else None,
        "fechamento_anterior": round(float(fechamento_anterior), 4) if fechamento_anterior else None,
        "minimo_dia": round(float(minimo_dia), 4) if minimo_dia else None,
        "maximo_dia": round(float(maximo_dia), 4) if maximo_dia else None,
        "volume_medio_3m": int(volume) if volume else None,
    }


def buscar_cotacao(ticker: str) -> dict[str, Any]:
    """Busca cotação atual de uma ação/FII brasileira ou internacional."""
    ticker_yahoo, mercado = _detectar_ticker_yahoo(ticker)

    cached = _cache_valido(ticker_yahoo)
    if cached:
        logger.debug("Cotação {} servida do cache", ticker_yahoo)
        return {k: v for k, v in cached.items() if not k.startswith("_")}

    logger.info("Buscando cotação {} ({})", ticker_yahoo, mercado)
    dados = _buscar_yahoo(ticker_yahoo)

    resultado: dict[str, Any] = {
        "ticker": ticker.upper().strip(),
        "ticker_yahoo": ticker_yahoo,
        "mercado": mercado,
        "atualizado_em": datetime.now().isoformat(timespec="seconds"),
        **dados,
    }

    _CACHE[ticker_yahoo] = {**resultado, "_ts": time.time()}
    return resultado


def invalidar_cache(ticker: str | None = None) -> None:
    """Invalida cache de cotações."""
    if ticker is None:
        _CACHE.clear()
        logger.info("Cache de cotações limpo")
    else:
        ticker_yahoo, _ = _detectar_ticker_yahoo(ticker)
        _CACHE.pop(ticker_yahoo, None)
        logger.info("Cache invalidado para {}", ticker_yahoo)


def buscar_cotacoes_batch(tickers: list[str]) -> dict[str, dict]:
    """Busca cotações de múltiplos tickers em paralelo."""
    if not tickers:
        return {}

    def _fetch(ticker: str) -> tuple[str, dict | None]:
        try:
            return ticker.upper().strip(), buscar_cotacao(ticker)
        except Exception as e:
            logger.warning("Cotação indisponível para {}: {}", ticker, e)
            return ticker.upper().strip(), None

    resultados: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=min(8, len(tickers))) as executor:
        futures = {executor.submit(_fetch, t): t for t in tickers}
        for future in as_completed(futures):
            ticker_key, dados = future.result()
            if dados is not None:
                resultados[ticker_key] = dados

    return resultados
