"""Compatibilidade para importar o código em app/ como pacote investimentos_mercado.
"""

from __future__ import annotations

from pathlib import Path

_APP_ROOT = Path(__file__).resolve().parent.parent

__path__ = [str(_APP_ROOT), str(Path(__file__).resolve().parent)]
