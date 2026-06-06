"""normalizacao.py — utilitários de normalização de texto na camada de ingestão.
"""

from __future__ import annotations

import re
import unicodedata


def _as_text(value: object | None) -> str | None:
    if value is None:
        return None
    s = str(value)
    if not s:
        return None
    return s


def strip_accents(texto: str) -> str:
    """Remove acentos/diacríticos de uma string Unicode."""
    normal = unicodedata.normalize("NFKD", texto)
    return "".join(ch for ch in normal if not unicodedata.combining(ch))


def normalizar_texto_upper(value: object | None) -> str | None:
    """Normaliza texto para uso canônico: strip + espaços simples + UPPER."""
    s = _as_text(value)
    if s is None:
        return None
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return None
    return s.upper()


def normalizar_item_nome(value: object | None) -> str | None:
    """Nome de ativo: strip + espaços simples + sem acento + UPPER."""
    s = normalizar_texto_upper(value)
    if s is None:
        return None
    return strip_accents(s)


def normalizar_tag(value: object | None) -> str | None:
    """Tag: strip + espaços simples + lower."""
    s = _as_text(value)
    if s is None:
        return None
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s or None


def normalizar_nome_exibicao_pessoa(value: object | None) -> str:
    """Nome de exibição de pessoa: strip + espaços simples + UPPER."""
    s = normalizar_texto_upper(value)
    return s or "SEM NOME"
