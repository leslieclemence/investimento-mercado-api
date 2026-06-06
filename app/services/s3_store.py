"""s3_store.py — Camada de cache e persistência de indicadores no AWS S3.
"""

from __future__ import annotations

import json
from typing import Any

import boto3
from botocore.exceptions import ClientError, ProfileNotFound
from loguru import logger

from investimentos_mercado.config import get_settings


def _get_s3_client():
    settings = get_settings()
    if settings.s3_profile:
        try:
            session = boto3.Session(profile_name=settings.s3_profile, region_name=settings.s3_region)
            return session.client("s3")
        except ProfileNotFound:
            logger.warning("AWS Profile '{}' não encontrado. Usando credenciais padrão do ambiente.", settings.s3_profile)
    return boto3.client("s3", region_name=settings.s3_region)


_s3 = None


def get_s3():
    global _s3
    if _s3 is None:
        _s3 = _get_s3_client()
    return _s3


def read_json(key: str) -> dict | list | None:
    """Lê um objeto JSON do S3. Retorna None se não existir."""
    settings = get_settings()
    try:
        resp = get_s3().get_object(Bucket=settings.s3_bucket, Key=key)
        return json.loads(resp["Body"].read().decode("utf-8"))
    except ClientError as e:
        if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        logger.error("Erro ao ler S3 {}: {}", key, e)
        raise


def write_json(key: str, data: Any) -> None:
    """Escreve um dict/list como JSON no S3."""
    settings = get_settings()
    body = json.dumps(data, ensure_ascii=False, indent=2, default=str)
    get_s3().put_object(
        Bucket=settings.s3_bucket,
        Key=key,
        Body=body.encode("utf-8"),
        ContentType="application/json",
    )
    logger.debug("S3 escrito: {}", key)


def exists(key: str) -> bool:
    """Verifica se um objeto existe no S3."""
    settings = get_settings()
    try:
        get_s3().head_object(Bucket=settings.s3_bucket, Key=key)
        return True
    except ClientError:
        return False
