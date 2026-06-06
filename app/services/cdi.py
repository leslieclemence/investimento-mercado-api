"""cdi.py — Serviço de indicadores CDI via API do Banco Central.
"""

from __future__ import annotations

import asyncio
import json
import urllib.request
import urllib.error
from datetime import date, datetime, timedelta
from collections import defaultdict
from typing import Any

from loguru import logger

from investimentos_mercado.services import s3_store as s3

BCB_SERIE_CDI = 11
BCB_URL = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{serie}/dados"
CACHE_KEY = "cdi_cache.json"
CACHE_TTL_HOURS = 12


class CDIService:
    """Gerencia busca, cache e cálculos do CDI."""

    def __init__(self) -> None:
        self._cache: dict[str, Any] | None = None
        self._cache_ts: datetime | None = None
        self._load_cache_from_disk()

    async def get_dados(self, ano: int | None = None) -> dict[str, Any]:
        """Retorna dados CDI processados para o ano solicitado."""
        ano = ano or date.today().year

        if self._cache_valido(ano):
            return self._cache  # type: ignore

        dados_brutos = await self._fetch_bcb(ano)
        resultado = self._processar(dados_brutos, ano)

        self._cache = resultado
        self._cache_ts = datetime.now()
        self._save_cache_to_disk(resultado)

        return resultado

    def get_dados_sync(self, ano: int | None = None) -> dict[str, Any] | None:
        """Versão síncrona usando o cache em memória."""
        if self._cache and self._cache_valido(ano or date.today().year):
            return self._cache
        return None

    async def _fetch_bcb(self, ano: int) -> list[dict]:
        """Busca dados do SGS/BCB."""
        hoje = date.today()
        data_ini = f"01/01/{ano}"
        data_fim = hoje.strftime("%d/%m/%Y")

        url = (
            f"{BCB_URL.format(serie=BCB_SERIE_CDI)}"
            f"?formato=json"
            f"&dataInicial={data_ini}"
            f"&dataFinal={data_fim}"
        )

        logger.info("📡 Buscando CDI no BCB: {}", url)

        try:
            dados = await asyncio.to_thread(self._http_get_json, url)
            logger.info("✅ CDI: {} registros recebidos do BCB", len(dados))
            return dados
        except Exception as e:
            logger.error("❌ Erro ao buscar CDI do BCB: {}", e)
            cached = self._load_cache_from_disk()
            if cached:
                logger.warning("⚠️ Usando cache antigo do CDI como fallback")
                return cached.get("_raw", [])
            raise

    @staticmethod
    def _http_get_json(url: str) -> list[dict]:
        """GET síncrono com retry simples."""
        for tentativa in range(3):
            try:
                req = urllib.request.Request(url, headers={
                    "Accept": "application/json",
                    "User-Agent": "PainelInvestimentos/1.0",
                })
                with urllib.request.urlopen(req, timeout=15) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except (urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError) as e:
                if tentativa == 2:
                    raise
                logger.warning("⚠️ Tentativa {} falhou: {}, retentando...", tentativa + 1, e)
                import time
                time.sleep(2 * (tentativa + 1))
        return []

    def _processar(self, dados_brutos: list[dict], ano: int) -> dict[str, Any]:
        """Processa dados brutos do BCB."""
        if not dados_brutos:
            return self._resultado_vazio(ano)

        serie_diaria = []
        for item in dados_brutos:
            try:
                partes = item["data"].split("/")
                data_iso = f"{partes[2]}-{partes[1]}-{partes[0]}"
                valor = float(item["valor"].replace(",", "."))
                serie_diaria.append({"data": data_iso, "valor": valor})
            except (KeyError, ValueError, IndexError) as e:
                logger.warning("⚠️ Registro CDI inválido ignorado: {} — {}", item, e)
                continue

        if not serie_diaria:
            return self._resultado_vazio(ano)

        cdi_diario_atual = serie_diaria[-1]["valor"]
        fator_diario = 1 + cdi_diario_atual / 100
        cdi_anualizado = round((fator_diario ** 252 - 1) * 100, 2)

        meses_dict: dict[str, list[float]] = defaultdict(list)
        for item in serie_diaria:
            mes_key = item["data"][:7]
            meses_dict[mes_key].append(item["valor"])

        meses_resultado = []
        fator_acumulado_ano = 1.0

        for mes_key in sorted(meses_dict.keys()):
            taxas = meses_dict[mes_key]
            fator_mensal = 1.0
            for taxa in taxas:
                fator_mensal *= (1 + taxa / 100)

            cdi_mensal = round((fator_mensal - 1) * 100, 2)
            fator_acumulado_ano *= fator_mensal

            partes_mes = mes_key.split("-")
            nomes_mes = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
                         "Jul", "Ago", "Set", "Out", "Nov", "Dez"]
            idx_mes = int(partes_mes[1]) - 1
            label = f"{nomes_mes[idx_mes]}/{partes_mes[0]}"

            meses_resultado.append({
                "mes": mes_key,
                "label": label,
                "cdi_mensal": cdi_mensal,
                "cdi_acumulado": round((fator_acumulado_ano - 1) * 100, 2),
                "dias_uteis": len(taxas),
            })

        cdi_acumulado_ano = round((fator_acumulado_ano - 1) * 100, 2)

        return {
            "ano": ano,
            "cdi_anualizado": cdi_anualizado,
            "cdi_diario_atual": cdi_diario_atual,
            "cdi_acumulado_ano": cdi_acumulado_ano,
            "meses": meses_resultado,
            "serie_diaria": serie_diaria,
            "atualizado_em": datetime.now().isoformat(timespec="seconds"),
            "_raw": dados_brutos,
        }

    @staticmethod
    def _resultado_vazio(ano: int) -> dict[str, Any]:
        return {
            "ano": ano,
            "cdi_anualizado": 0,
            "cdi_diario_atual": 0,
            "cdi_acumulado_ano": 0,
            "meses": [],
            "serie_diaria": [],
            "atualizado_em": datetime.now().isoformat(timespec="seconds"),
            "_raw": [],
        }

    def _cache_valido(self, ano: int) -> bool:
        if not self._cache or not self._cache_ts:
            return False
        if self._cache.get("ano") != ano:
            return False
        idade = datetime.now() - self._cache_ts
        return idade < timedelta(hours=CACHE_TTL_HOURS)

    def _save_cache_to_disk(self, dados: dict) -> None:
        try:
            to_save = {k: v for k, v in dados.items() if k != "_raw"}
            to_save["_cache_ts"] = datetime.now().isoformat()
            s3.write_json(CACHE_KEY, to_save)
        except Exception as e:
            logger.warning("⚠️ Falha ao salvar cache CDI: {}", e)

    def _load_cache_from_disk(self) -> dict | None:
        try:
            dados = s3.read_json(CACHE_KEY)
            if not dados or not isinstance(dados, dict):
                return None
            ts = datetime.fromisoformat(dados.pop("_cache_ts", "2000-01-01"))
            idade = datetime.now() - ts
            if idade < timedelta(hours=CACHE_TTL_HOURS * 2):
                self._cache = dados
                self._cache_ts = ts
                logger.info("📦 Cache CDI carregado do S3 ({} horas atrás)", round(idade.total_seconds() / 3600, 1))
                return dados
        except Exception as e:
            logger.warning("⚠️ Falha ao carregar cache CDI do S3: {}", e)
        return None


cdi_service = CDIService()
