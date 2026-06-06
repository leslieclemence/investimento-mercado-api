"""indicadores.py — Serviço genérico de indicadores econômicos via API do BCB.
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

BCB_URL = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{serie}/dados"
PTAX_URL = (
    "https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
    "CotacaoDolarPeriodo(dataInicial=@dataInicial,dataFinalCotacao=@dataFinalCotacao)"
)
CACHE_TTL_HOURS = 12
CACHE_INDICADORES_PREFIX = "cache_indicadores/"

NOMES_MES = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
             "Jul", "Ago", "Set", "Out", "Nov", "Dez"]

INDICADORES_CONFIG: dict[str, dict[str, Any]] = {
    "cdi": {
        "serie_bcb": 11,
        "nome": "CDI",
        "descricao": "Certificado de Depósito Interbancário",
        "icone": "💰",
        "cor": "blue",
        "tipo": "diario",
        "unidade": "%",
        "ano_inicio": 2017,
    },
    "ipca": {
        "serie_bcb": 433,
        "nome": "IPCA",
        "descricao": "Índice de Preços ao Consumidor Amplo",
        "icone": "📊",
        "cor": "rose",
        "tipo": "mensal",
        "unidade": "%",
        "ano_inicio": 2017,
    },
    "igpm": {
        "serie_bcb": 189,
        "nome": "IGP-M",
        "descricao": "Índice Geral de Preços — Mercado",
        "icone": "📈",
        "cor": "amber",
        "tipo": "mensal",
        "unidade": "%",
        "ano_inicio": 2017,
    },
    "ipca15": {
        "serie_bcb": 7478,
        "nome": "IPCA-15",
        "descricao": "Prévia da inflação oficial",
        "icone": "📋",
        "cor": "purple",
        "tipo": "mensal",
        "unidade": "%",
        "ano_inicio": 2017,
    },
    "dolar": {
        "serie_bcb": None,
        "nome": "Dólar PTAX",
        "descricao": "Cotação de fechamento do dólar comercial (PTAX venda)",
        "icone": "💵",
        "cor": "emerald",
        "tipo": "cotacao",
        "unidade": "R$",
        "ano_inicio": 2017,
    },
}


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


def _label_mes(mes_key: str) -> str:
    """'2026-01' → 'Jan/2026'"""
    partes = mes_key.split("-")
    idx = int(partes[1]) - 1
    return f"{NOMES_MES[idx]}/{partes[0]}"


class IndicadorService:
    """Gerencia busca, cache e cálculos de um indicador econômico."""

    def __init__(self, indicador_id: str, config: dict[str, Any]) -> None:
        self.id = indicador_id
        self.config = config
        self._cache: dict[int, dict[str, Any]] = {}
        self._cache_ts: dict[int, datetime] = {}
        self._cache_key = f"{CACHE_INDICADORES_PREFIX}{indicador_id}_cache.json"
        self._load_cache_from_disk()

    async def get_dados(self, ano: int | None = None) -> dict[str, Any]:
        """Retorna dados processados para o ano solicitado."""
        ano = ano or date.today().year

        if self._cache_valido(ano):
            return self._cache[ano]

        dados_brutos = await self._fetch_bcb(ano)
        resultado = self._processar(dados_brutos, ano)

        self._cache[ano] = resultado
        self._cache_ts[ano] = datetime.now()
        self._save_cache_to_disk()

        return resultado

    def get_resumo(self, ano: int | None = None) -> dict[str, Any]:
        """Resumo rápido do indicador para exibição no frontend."""
        ano = ano or date.today().year
        dados = self._cache.get(ano)
        if not dados:
            return {
                "id": self.id,
                "nome": self.config["nome"],
                "icone": self.config["icone"],
                "cor": self.config["cor"],
                "valor_principal": None,
                "label_principal": "Sem dados",
                "valor_acumulado_ano": None,
            }

        if self.config["tipo"] == "diario":
            return {
                "id": self.id,
                "nome": self.config["nome"],
                "icone": self.config["icone"],
                "cor": self.config["cor"],
                "valor_principal": dados.get("taxa_anualizada"),
                "label_principal": "a.a.",
                "valor_acumulado_ano": dados.get("acumulado_ano"),
            }
        else:
            meses = dados.get("meses", [])
            ultimo = meses[-1]["valor_mensal"] if meses else None
            return {
                "id": self.id,
                "nome": self.config["nome"],
                "icone": self.config["icone"],
                "cor": self.config["cor"],
                "valor_principal": ultimo,
                "label_principal": "último mês",
                "valor_acumulado_ano": dados.get("acumulado_ano"),
            }

    async def _fetch_bcb(self, ano: int) -> list[dict]:
        """Busca dados da série no SGS do Banco Central."""
        hoje = date.today()
        data_ini = f"01/01/{ano}"
        data_fim = hoje.strftime("%d/%m/%Y")

        url = (
            f"{BCB_URL.format(serie=self.config['serie_bcb'])}"
            f"?formato=json"
            f"&dataInicial={data_ini}"
            f"&dataFinal={data_fim}"
        )

        logger.info("📡 Buscando {} no BCB: {}", self.config["nome"], url)

        try:
            dados = await asyncio.to_thread(_http_get_json, url)
            logger.info("✅ {}: {} registros recebidos", self.config["nome"], len(dados))
            return dados
        except Exception as e:
            logger.error("❌ Erro ao buscar {} do BCB: {}", self.config["nome"], e)
            if ano in self._cache:
                logger.warning("⚠️ Usando cache antigo de {} como fallback", self.config["nome"])
                return self._cache[ano].get("_raw", [])
            raise

    def _processar(self, dados_brutos: list[dict], ano: int) -> dict[str, Any]:
        if self.config["tipo"] == "diario":
            return self._processar_diario(dados_brutos, ano)
        else:
            return self._processar_mensal(dados_brutos, ano)

    def _processar_diario(self, dados_brutos: list[dict], ano: int) -> dict[str, Any]:
        """Processa indicador com dados diários (CDI)."""
        if not dados_brutos:
            return self._resultado_vazio(ano)

        serie = []
        for item in dados_brutos:
            try:
                partes = item["data"].split("/")
                data_iso = f"{partes[2]}-{partes[1]}-{partes[0]}"
                valor = float(str(item["valor"]).replace(",", "."))
                serie.append({"data": data_iso, "valor": valor})
            except (KeyError, ValueError, IndexError) as e:
                logger.warning("⚠️ Registro inválido ignorado: {} — {}", item, e)

        if not serie:
            return self._resultado_vazio(ano)

        taxa_diaria = serie[-1]["valor"]
        taxa_anualizada = round(((1 + taxa_diaria / 100) ** 252 - 1) * 100, 2)

        meses_dict: dict[str, list[float]] = defaultdict(list)
        for item in serie:
            meses_dict[item["data"][:7]].append(item["valor"])

        meses_resultado = []
        fator_acumulado = 1.0

        for mes_key in sorted(meses_dict):
            taxas = meses_dict[mes_key]
            fator = 1.0
            for t in taxas:
                fator *= (1 + t / 100)

            mensal = round((fator - 1) * 100, 2)
            fator_acumulado *= fator

            meses_resultado.append({
                "mes": mes_key,
                "label": _label_mes(mes_key),
                "valor_mensal": mensal,
                "acumulado": round((fator_acumulado - 1) * 100, 2),
                "dias_uteis": len(taxas),
            })

        return {
            "indicador": self.id,
            "nome": self.config["nome"],
            "ano": ano,
            "taxa_anualizada": taxa_anualizada,
            "taxa_diaria": taxa_diaria,
            "acumulado_ano": round((fator_acumulado - 1) * 100, 2),
            "meses": meses_resultado,
            "atualizado_em": datetime.now().isoformat(timespec="seconds"),
            "_raw": dados_brutos,
        }

    def _processar_mensal(self, dados_brutos: list[dict], ano: int) -> dict[str, Any]:
        """Processa indicador com dados mensais (IPCA, IGP-M)."""
        if not dados_brutos:
            return self._resultado_vazio(ano)

        meses_resultado = []
        fator_acumulado = 1.0

        for item in dados_brutos:
            try:
                partes = item["data"].split("/")
                mes_key = f"{partes[2]}-{partes[1]}"
                valor = float(str(item["valor"]).replace(",", "."))

                fator_acumulado *= (1 + valor / 100)

                meses_resultado.append({
                    "mes": mes_key,
                    "label": _label_mes(mes_key),
                    "valor_mensal": round(valor, 2),
                    "acumulado": round((fator_acumulado - 1) * 100, 2),
                })
            except (KeyError, ValueError, IndexError) as e:
                logger.warning("⚠️ Registro inválido ignorado: {} — {}", item, e)

        return {
            "indicador": self.id,
            "nome": self.config["nome"],
            "ano": ano,
            "taxa_anualizada": None,
            "acumulado_ano": round((fator_acumulado - 1) * 100, 2),
            "meses": meses_resultado,
            "atualizado_em": datetime.now().isoformat(timespec="seconds"),
            "_raw": dados_brutos,
        }

    def _resultado_vazio(self, ano: int) -> dict[str, Any]:
        return {
            "indicador": self.id,
            "nome": self.config["nome"],
            "ano": ano,
            "taxa_anualizada": None,
            "taxa_diaria": None,
            "acumulado_ano": 0,
            "meses": [],
            "atualizado_em": datetime.now().isoformat(timespec="seconds"),
            "_raw": [],
        }

    def _cache_valido(self, ano: int) -> bool:
        if ano not in self._cache or ano not in self._cache_ts:
            return False
        idade = datetime.now() - self._cache_ts[ano]
        return idade < timedelta(hours=CACHE_TTL_HOURS)

    def _save_cache_to_disk(self) -> None:
        try:
            to_save = {}
            for ano, dados in self._cache.items():
                clean = {k: v for k, v in dados.items() if k != "_raw"}
                clean["_cache_ts"] = self._cache_ts.get(ano, datetime.now()).isoformat()
                to_save[str(ano)] = clean
            s3.write_json(self._cache_key, to_save)
        except Exception as e:
            logger.warning("⚠️ Falha ao salvar cache {}: {}", self.id, e)

    def _load_cache_from_disk(self) -> None:
        try:
            all_data = s3.read_json(self._cache_key)
            if not all_data or not isinstance(all_data, dict):
                return
            for ano_str, dados in all_data.items():
                ts = datetime.fromisoformat(dados.pop("_cache_ts", "2000-01-01"))
                idade = datetime.now() - ts
                if idade < timedelta(hours=CACHE_TTL_HOURS * 2):
                    ano = int(ano_str)
                    self._cache[ano] = dados
                    self._cache_ts[ano] = ts
            if self._cache:
                logger.info("📦 Cache {} carregado do S3 ({} anos)",
                            self.id, len(self._cache))
        except Exception as e:
            logger.warning("⚠️ Falha ao carregar cache {}: {}", self.id, e)


class IndiceMensalService(IndicadorService):
    """Cálculo acumulado 12 meses para inflações."""

    async def get_dados(self, ano: int | None = None) -> dict[str, Any]:
        ano = ano or date.today().year
        resultado = await super().get_dados(ano)

        if resultado.get("taxa_anualizada") is None:
            try:
                resultado["taxa_anualizada"] = await self._calcular_12m(ano)
            except Exception as e:
                logger.warning("⚠️ Não foi possível calcular {} 12m: {}", self.config["nome"], e)

        return resultado

    async def _calcular_12m(self, ano: int) -> float | None:
        hoje = date.today()
        data_ini = date(ano - 1, hoje.month, 1)

        url = (
            f"{BCB_URL.format(serie=self.config['serie_bcb'])}"
            f"?formato=json"
            f"&dataInicial={data_ini.strftime('%d/%m/%Y')}"
            f"&dataFinal={hoje.strftime('%d/%m/%Y')}"
        )

        try:
            dados = await asyncio.to_thread(_http_get_json, url)
            if not dados:
                return None

            ultimos12 = dados[-12:] if len(dados) >= 12 else dados
            fator = 1.0
            for item in ultimos12:
                valor = float(str(item["valor"]).replace(",", "."))
                fator *= (1 + valor / 100)

            return round((fator - 1) * 100, 2)
        except Exception:
            return None


class DolarPTAXService(IndicadorService):
    """Cotação Dólar PTAX via Olinda."""

    async def _fetch_bcb(self, ano: int) -> list[dict]:
        hoje = date.today()
        data_ini = f"01-01-{ano}"
        data_fim = hoje.strftime("%m-%d-%Y")

        url = (
            f"{PTAX_URL}"
            f"?@dataInicial='{data_ini}'"
            f"&@dataFinalCotacao='{data_fim}'"
            f"&$format=json"
            f"&$orderby=dataHoraCotacao asc"
        )

        logger.info("📡 Buscando Dólar PTAX: {}", url)

        try:
            dados = await asyncio.to_thread(_http_get_json_olinda, url)
            logger.info("✅ Dólar PTAX: {} registros recebidos", len(dados))
            return dados
        except Exception as e:
            logger.error("❌ Erro ao buscar Dólar PTAX: {}", e)
            if ano in self._cache:
                logger.warning("⚠️ Usando cache antigo de Dólar PTAX como fallback")
                return self._cache[ano].get("_raw", [])
            raise

    def _processar(self, dados_brutos: list[dict], ano: int) -> dict[str, Any]:
        if not dados_brutos:
            return self._resultado_vazio(ano)

        cotacoes_por_dia: dict[str, float] = {}
        for item in dados_brutos:
            try:
                dt_str = item["dataHoraCotacao"]
                data_iso = dt_str[:10]
                cotacao = float(item["cotacaoVenda"])
                cotacoes_por_dia[data_iso] = cotacao
            except (KeyError, ValueError, TypeError) as e:
                logger.warning("⚠️ Registro PTAX inválido ignorado: {} — {}", item, e)

        if not cotacoes_por_dia:
            return self._resultado_vazio(ano)

        serie = sorted(cotacoes_por_dia.items())
        cotacao_atual = serie[-1][1]
        cotacao_inicio_ano = serie[0][1]
        var_ano = round(((cotacao_atual / cotacao_inicio_ano) - 1) * 100, 2)

        meses_dict: dict[str, list[float]] = defaultdict(list)
        for data_iso, cotacao in serie:
            mes_key = data_iso[:7]
            meses_dict[mes_key].append(cotacao)

        meses_resultado = []
        cot_ref_anterior = cotacao_inicio_ano

        for mes_key in sorted(meses_dict):
            cotacoes = meses_dict[mes_key]
            fechamento = cotacoes[-1]
            media = sum(cotacoes) / len(cotacoes)
            var_mensal = round(((fechamento / cot_ref_anterior) - 1) * 100, 2)

            meses_resultado.append({
                "mes": mes_key,
                "label": _label_mes(mes_key),
                "valor_mensal": var_mensal,
                "cotacao_fechamento": round(fechamento, 4),
                "cotacao_media": round(media, 4),
                "acumulado": round(((fechamento / cotacao_inicio_ano) - 1) * 100, 2),
                "dias_uteis": len(cotacoes),
            })
            cot_ref_anterior = fechamento

        return {
            "indicador": self.id,
            "nome": self.config["nome"],
            "ano": ano,
            "taxa_anualizada": var_ano,
            "cotacao_atual": cotacao_atual,
            "acumulado_ano": var_ano,
            "meses": meses_resultado,
            "atualizado_em": datetime.now().isoformat(timespec="seconds"),
            "_raw": dados_brutos,
        }

    def get_cotacao_na_data(self, ano_mes: str) -> float | None:
        """Busca cotação do dólar na competência."""
        try:
            ano = int(ano_mes[:4])
            dados = self._cache.get(ano)
            if not dados:
                return None

            hoje_mes = date.today().strftime("%Y-%m")
            if ano_mes == hoje_mes:
                return dados.get("cotacao_atual")

            for m in dados.get("meses", []):
                if m["mes"] == ano_mes:
                    return m.get("cotacao_fechamento")

            if dados.get("meses"):
                return dados["meses"][-1].get("cotacao_fechamento")

            return dados.get("cotacao_atual")
        except Exception:
            return None

    def get_resumo(self, ano: int | None = None) -> dict[str, Any]:
        ano = ano or date.today().year
        dados = self._cache.get(ano)
        if not dados or not dados.get("cotacao_atual"):
            return {
                "id": self.id,
                "nome": self.config["nome"],
                "icone": self.config["icone"],
                "cor": self.config["cor"],
                "valor_principal": None,
                "label_principal": "Sem dados",
                "valor_acumulado_ano": None,
            }

        return {
            "id": self.id,
            "nome": self.config["nome"],
            "icone": self.config["icone"],
            "cor": self.config["cor"],
            "valor_principal": dados["cotacao_atual"],
            "label_principal": "PTAX venda",
            "valor_acumulado_ano": dados.get("acumulado_ano"),
        }


def _http_get_json_olinda(url: str) -> list[dict]:
    for tentativa in range(3):
        try:
            url_encoded = url.replace(" ", "%20")
            req = urllib.request.Request(url_encoded, headers={
                "Accept": "application/json",
                "User-Agent": "PainelInvestimentos/1.0",
            })
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return data.get("value", [])
        except (urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError) as e:
            if tentativa == 2:
                raise
            logger.warning("⚠️ PTAX tentativa {} falhou: {}, retentando...", tentativa + 1, e)
            import time
            time.sleep(2 * (tentativa + 1))
    return []


def _criar_servico(indicador_id: str, config: dict) -> IndicadorService:
    if indicador_id in ("ipca", "igpm", "ipca15"):
        return IndiceMensalService(indicador_id, config)
    if indicador_id == "dolar":
        return DolarPTAXService(indicador_id, config)
    return IndicadorService(indicador_id, config)


indicadores: dict[str, IndicadorService] = {
    ind_id: _criar_servico(ind_id, cfg)
    for ind_id, cfg in INDICADORES_CONFIG.items()
}


async def carregar_todos(ano: int | None = None) -> dict[str, dict]:
    ano = ano or date.today().year
    resultados = {}

    tasks = {
        ind_id: svc.get_dados(ano)
        for ind_id, svc in indicadores.items()
    }

    for ind_id, coro in tasks.items():
        try:
            resultados[ind_id] = await coro
        except Exception as e:
            logger.warning("⚠️ Falha ao carregar {}: {}", ind_id, e)
            resultados[ind_id] = indicadores[ind_id]._resultado_vazio(ano)

    return resultados


def get_resumos(ano: int | None = None) -> list[dict]:
    return [svc.get_resumo(ano) for svc in indicadores.values()]


def listar_indicadores() -> list[dict]:
    return [
        {
            "id": ind_id,
            "nome": cfg["nome"],
            "descricao": cfg["descricao"],
            "icone": cfg["icone"],
            "cor": cfg["cor"],
            "tipo": cfg["tipo"],
            "unidade": cfg["unidade"],
        }
        for ind_id, cfg in INDICADORES_CONFIG.items()
    ]
