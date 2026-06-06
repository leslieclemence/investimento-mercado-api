"""tesouro.py — Serviço de preços em tempo real do Tesouro Direto.
"""

from __future__ import annotations

import io
import json
import time
from datetime import date, timedelta
from typing import Any

import httpx
import pandas as pd
from loguru import logger

from investimentos_mercado.services import s3_store as s3
from investimentos_mercado.services.normalizacao import normalizar_item_nome

_CSV_URL = (
    "https://www.tesourotransparente.gov.br/ckan/dataset/"
    "df56aa42-484a-4a59-8184-7676580c81e3/resource/"
    "796d2059-14e9-44e3-80c9-2d9e30b405c1/download/precotaxatesourodireto.csv"
)
CACHE_INDICADORES_PREFIX = "cache_indicadores/"
_CACHE_KEY = f"{CACHE_INDICADORES_PREFIX}tesouro_cache.json"
_MEM_TTL = 60 * 60
_HIST_TTL = 60 * 60 * 12

_cache_ts: float = 0.0
_cache_precos: dict[tuple[str, str], float] = {}
_cache_data_base: str = ""
_cache_historico: dict[tuple[str, str], list[dict]] = {}
_cache_hist_ts: float = 0.0

_SIGLA_PARA_TIPO: dict[str, str] = {
    "LFT":        "Tesouro Selic",
    "LTN":        "Tesouro Prefixado",
    "NTNB PRINC": "Tesouro IPCA+",
    "NTN-B PRINC":"Tesouro IPCA+",
    "NTNBPRINC":  "Tesouro IPCA+",
    "NTN-B":      "Tesouro IPCA+ com Juros Semestrais",
    "NTNB":       "Tesouro IPCA+ com Juros Semestrais",
    "NTN-F":      "Tesouro Prefixado com Juros Semestrais",
    "NTNF":       "Tesouro Prefixado com Juros Semestrais",
    "NTN-C":      "Tesouro IGPM+ com Juros Semestrais",
    "NTNC":       "Tesouro IGPM+ com Juros Semestrais",
}

_DIA_VENCIMENTO: dict[str, int] = {
    "Tesouro Selic":                           1,
    "Tesouro Prefixado":                       1,
    "Tesouro Prefixado com Juros Semestrais":  1,
    "Tesouro IPCA+":                          15,
    "Tesouro IPCA+ com Juros Semestrais":     15,
    "Tesouro IGPM+ com Juros Semestrais":      1,
    "Tesouro Renda+ Aposentadoria Extra":     15,
    "Tesouro Educa+":                         15,
}

_MESES_PT: dict[str, int] = {
    "JAN": 1, "FEV": 2, "MAR": 3, "ABR": 4, "MAI": 5, "JUN": 6,
    "JUL": 7, "AGO": 8, "SET": 9, "OUT": 10, "NOV": 11, "DEZ": 12,
}


def _csv_para_dict(conteudo: str) -> tuple[dict[tuple[str, str], float], str]:
    df = pd.read_csv(
        io.StringIO(conteudo),
        sep=";",
        decimal=",",
        parse_dates=["Data Vencimento", "Data Base"],
        dayfirst=True,
    )
    ultima = df["Data Base"].max()
    df = df[df["Data Base"] == ultima].copy()
    data_base = str(ultima.date())

    precos: dict[tuple[str, str], float] = {}
    for _, row in df.iterrows():
        tipo = str(row["Tipo Titulo"]).strip()
        venc = row["Data Vencimento"]
        pu = row["PU Venda Manha"]
        if pd.notna(pu) and pd.notna(venc):
            precos[(tipo, venc.strftime("%Y-%m-%d"))] = float(pu)

    return precos, data_base


def _csv_para_historico(conteudo: str) -> dict[tuple[str, str], list[dict]]:
    try:
        df_head = pd.read_csv(io.StringIO(conteudo), sep=";", nrows=0)
        has_taxa = "Taxa Venda Manha" in df_head.columns
        usecols = ["Tipo Titulo", "Data Vencimento", "Data Base", "PU Venda Manha"]
        if has_taxa:
            usecols.append("Taxa Venda Manha")

        df = pd.read_csv(
            io.StringIO(conteudo),
            sep=";",
            decimal=",",
            parse_dates=["Data Vencimento", "Data Base"],
            dayfirst=True,
            usecols=usecols,
        )
    except Exception as exc:
        logger.warning("Erro ao parsear histórico do TD: {}", exc)
        return {}

    df = df.dropna(subset=["PU Venda Manha", "Data Vencimento", "Data Base"]).copy()
    cinco_anos = pd.Timestamp.now() - pd.DateOffset(years=5)
    df = df[df["Data Base"] >= cinco_anos].copy()
    df = df.sort_values("Data Base")

    historico: dict[tuple[str, str], list[dict]] = {}

    for (tipo_raw, venc_ts), grupo in df.groupby(["Tipo Titulo", "Data Vencimento"]):
        tipo = str(tipo_raw).strip()
        try:
            venc_iso = pd.Timestamp(venc_ts).strftime("%Y-%m-%d")
        except Exception:
            continue

        datas = grupo["Data Base"].dt.strftime("%Y-%m-%d").values.tolist()
        pus = grupo["PU Venda Manha"].values.tolist()
        taxas = grupo["Taxa Venda Manha"].values.tolist() if has_taxa else []

        serie: list[dict] = []
        for i, (d, pu) in enumerate(zip(datas, pus)):
            try:
                pu_f = float(pu)
                if pd.isna(pu_f):
                    continue
            except (TypeError, ValueError):
                continue
            entry: dict[str, Any] = {"data": d, "pu_venda": round(pu_f, 4)}
            if has_taxa and i < len(taxas):
                try:
                    tx = float(taxas[i])
                    if not pd.isna(tx):
                        entry["taxa_venda"] = round(tx, 4)
                except (TypeError, ValueError):
                    pass
            serie.append(entry)

        if serie:
            historico[(tipo, venc_iso)] = serie

    logger.info("Histórico TD: {} séries parseadas (últimos 5 anos)", len(historico))
    return historico


def _salvar_cache_disco(precos: dict[tuple[str, str], float], data_base: str) -> None:
    try:
        payload = {
            "data_base": data_base,
            "gerado_em": date.today().isoformat(),
            "precos": {f"{t}||{v}": p for (t, v), p in precos.items()},
        }
        s3.write_json(_CACHE_KEY, payload)
        logger.debug("Cache do Tesouro Direto salvo no S3 ({} títulos)", len(precos))
    except Exception as e:
        logger.warning("Não foi possível salvar cache do TD no S3: {}", e)


def _carregar_cache_disco() -> tuple[dict[tuple[str, str], float], str] | None:
    try:
        payload = s3.read_json(_CACHE_KEY)
        if not payload or not isinstance(payload, dict):
            return None
        gerado = payload.get("gerado_em", "")
        hoje = date.today().isoformat()
        ontem = (date.today() - timedelta(days=1)).isoformat()
        if gerado not in (hoje, ontem):
            logger.debug("Cache do TD no S3 está desatualizado ({})", gerado)
            return None
        precos = {
            (k.split("||")[0], k.split("||")[1]): v
            for k, v in payload["precos"].items()
        }
        data_base = payload.get("data_base", "")
        logger.info("📦 Cache do Tesouro Direto carregado do S3 (data base: {})", data_base)
        return precos, data_base
    except Exception as e:
        logger.warning("Erro ao ler cache do TD no S3: {}", e)
        return None


def _baixar_precos() -> dict[tuple[str, str], float]:
    global _cache_data_base, _cache_historico, _cache_hist_ts

    logger.info("Baixando CSV de preços do Tesouro Direto (~13 MB)…")
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        resp = client.get(_CSV_URL)
        resp.raise_for_status()
        conteudo = resp.text

    precos, data_base = _csv_para_dict(conteudo)
    _cache_data_base = data_base
    logger.info("Preços do TD baixados — data base: {} ({} títulos)", data_base, len(precos))
    _salvar_cache_disco(precos, data_base)

    try:
        _cache_historico = _csv_para_historico(conteudo)
        _cache_hist_ts = time.time()
    except Exception as exc:
        logger.warning("⚠️ Erro ao parsear histórico do TD: {}", exc)

    return precos


def _get_precos() -> dict[tuple[str, str], float]:
    global _cache_ts, _cache_precos, _cache_data_base

    if _cache_precos and (time.time() - _cache_ts) < _MEM_TTL:
        return _cache_precos

    disco = _carregar_cache_disco()
    if disco:
        _cache_precos, _cache_data_base = disco
        _cache_ts = time.time()
        return _cache_precos

    _cache_precos = _baixar_precos()
    _cache_ts = time.time()
    return _cache_precos


async def precarregar() -> None:
    import asyncio
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, _get_precos)
        logger.info("✅ Tesouro Direto pré-carregado (data base: {})", _cache_data_base)
    except Exception as e:
        logger.warning("⚠️ Falha ao pré-carregar Tesouro Direto: {}", e)


def _get_historico() -> dict[tuple[str, str], list[dict]]:
    global _cache_historico, _cache_hist_ts

    if _cache_historico and (time.time() - _cache_hist_ts) < _HIST_TTL:
        return _cache_historico

    logger.info("Cache histórico do TD expirado — baixando CSV para histórico…")
    _baixar_precos()
    return _cache_historico


def listar_titulos_disponiveis() -> list[dict]:
    precos = _get_precos()
    hoje = date.today()
    titulos = []
    for (tipo, venc), pu in precos.items():
        try:
            venc_date = date.fromisoformat(venc)
        except ValueError:
            continue
        if venc_date > hoje:
            titulos.append({
                "tipo_td": tipo,
                "vencimento": venc,
                "nome_display": f"{tipo} {venc[:4]}",
                "pu_venda": round(pu, 4),
            })
    titulos.sort(key=lambda x: (x["tipo_td"], x["vencimento"]))
    return titulos


def buscar_panorama_tesouro(item: str, periodo: str = "1y") -> dict[str, Any] | None:
    precos = _get_precos()
    candidatos = _normalizar_item(item)

    tipo_match: str | None = None
    venc_match: str | None = None
    pu_atual: float | None = None

    for tipo, venc in candidatos:
        pu = precos.get((tipo, venc))
        if pu:
            tipo_match, venc_match, pu_atual = tipo, venc, pu
            break
        ano = venc[:4]
        for (t, v), p in precos.items():
            if t == tipo and v.startswith(ano):
                tipo_match, venc_match, pu_atual = t, v, p
                break
        if tipo_match:
            break

    if not tipo_match or not venc_match:
        return None

    historico_completo = _get_historico()
    serie_completa = historico_completo.get((tipo_match, venc_match), [])

    periodos_dias: dict[str, int | None] = {
        "1m": 30, "3m": 90, "6m": 180,
        "1y": 365, "2y": 730, "5y": 1825, "max": None,
    }
    dias = periodos_dias.get(periodo, 365)

    if dias is not None:
        data_inicio = (date.today() - timedelta(days=dias)).isoformat()
        serie_filtrada = [s for s in serie_completa if s["data"] >= data_inicio]
    else:
        serie_filtrada = serie_completa

    metricas: dict[str, Any] = {}
    if serie_completa:
        pus = [s["pu_venda"] for s in serie_completa]
        pu_ref = pu_atual or pus[-1]

        if pu_ref:
            for label, trading_days in [("5d", 5), ("1m", 21), ("3m", 63), ("6m", 126), ("1y", 252)]:
                if len(pus) >= trading_days:
                    base = pus[-trading_days]
                    if base:
                        metricas[label] = round(((pu_ref - base) / base) * 100, 2)

            ano_str = str(date.today().year)
            serie_ano = [s for s in serie_completa if s["data"].startswith(ano_str)]
            if serie_ano:
                base_ano = serie_ano[0]["pu_venda"]
                if base_ano:
                    metricas["ytd"] = round(((pu_ref - base_ano) / base_ano) * 100, 2)

            janela_52 = pus[-252:] if len(pus) >= 252 else pus
            metricas["maxima_52s"] = round(max(janela_52), 4)
            metricas["minima_52s"] = round(min(janela_52), 4)

    taxa_atual: float | None = None
    if serie_completa:
        taxa_atual = serie_completa[-1].get("taxa_venda")

    return {
        "nome": item,
        "tipo_td": tipo_match,
        "vencimento": venc_match,
        "nome_display": f"{tipo_match} {venc_match[:4]}",
        "pu_atual": pu_atual,
        "taxa_atual": taxa_atual,
        "data_base": _cache_data_base,
        "historico": serie_filtrada,
        "metricas": metricas,
        "periodo": periodo,
    }


def _normalizar_item(item: str) -> list[tuple[str, str]]:
    item_upper = item.upper().strip()
    candidatos: list[tuple[str, str]] = []

    for sigla, tipo in _SIGLA_PARA_TIPO.items():
        if item_upper.startswith(sigla):
            resto = item_upper[len(sigla):].strip()
            venc = _parse_mes_ano(resto, tipo)
            if venc:
                candidatos.append((tipo, venc))

    for tipo_td in _DIA_VENCIMENTO:
        prefixo = tipo_td.upper()
        if item_upper.startswith(prefixo):
            resto = item_upper[len(prefixo):].strip()
            venc = _parse_mes_ano(resto, tipo_td)
            if venc:
                candidatos.append((tipo_td, venc))

    return candidatos


def _parse_mes_ano(texto: str, tipo: str) -> str | None:
    dia = _DIA_VENCIMENTO.get(tipo, 1)
    texto = texto.strip().rstrip(")")

    if "/" in texto:
        partes = texto.split("/")
        if len(partes) == 2:
            mes_str, ano_str = partes[0].strip(), partes[1].strip()
            mes = _MESES_PT.get(mes_str[:3].upper())
            try:
                ano = int(ano_str[:4])
                if mes and 2000 <= ano <= 2100:
                    return f"{ano:04d}-{mes:02d}-{dia:02d}"
            except ValueError:
                pass

    if texto.isdigit() and len(texto) == 4:
        try:
            ano = int(texto)
            if 2000 <= ano <= 2100:
                mes = _mes_padrao(tipo)
                return f"{ano:04d}-{mes:02d}-{dia:02d}"
        except ValueError:
            pass

    return None


def _mes_padrao(tipo: str) -> int:
    t = tipo.upper()
    if "SELIC" in t:
        return 3
    if "IPCA" in t or "IGPM" in t:
        return 8
    return 1


def buscar_pu_tesouro(item: str) -> dict[str, Any] | None:
    """Busca o PU Venda Manhã mais recente para um título do Tesouro Direto."""
    precos = _get_precos()
    candidatos = _normalizar_item(item)

    for tipo, venc in candidatos:
        pu = precos.get((tipo, venc))
        if pu:
            return {
                "tipo_td": tipo,
                "vencimento": venc,
                "pu_venda": pu,
                "data_base": _cache_data_base,
            }

        ano = venc[:4]
        for (t, v), p in precos.items():
            if t == tipo and v.startswith(ano):
                logger.debug("TD fallback por ano: {} → ({}, {})", item, t, v)
                return {
                    "tipo_td": t,
                    "vencimento": v,
                    "pu_venda": p,
                    "data_base": _cache_data_base,
                }

    logger.debug("TD: nenhum match para '{}'", item)
    return None


def nome_display_tesouro(item: str) -> str:
    """Converte nomes de siglas B3/XP para nomes amigáveis do Tesouro Direto."""
    import re as _re

    normalizado = normalizar_item_nome(item)
    if normalizado is None:
        return item.strip()

    if normalizado.startswith("TESOURO"):
        return normalizado

    siglas_ordenadas = sorted(_SIGLA_PARA_TIPO.keys(), key=len, reverse=True)
    for sigla in siglas_ordenadas:
        if normalizado.startswith(sigla):
            tipo = _SIGLA_PARA_TIPO[sigla]
            resto = normalizado[len(sigla):].strip()
            match = _re.search(r"(\d{4})", resto)
            nome = f"{tipo} {match.group(1)}" if match else tipo
            return normalizar_item_nome(nome) or nome

    return normalizado


def invalidar_cache() -> None:
    global _cache_ts
    _cache_ts = 0.0
    logger.info("Cache de preços do Tesouro Direto invalidado")
