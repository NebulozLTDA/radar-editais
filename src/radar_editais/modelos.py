"""Modelos do Hugging Face rodando em CPU via ONNX: embedding e reranker."""

import threading
from collections.abc import Callable, Iterable

import numpy as np
from fastembed import TextEmbedding
from fastembed.common.model_description import ModelSource, PoolingType
from fastembed.rerank.cross_encoder import TextCrossEncoder

from . import config

_LOCAL = f"{config.MODELO_EMBEDDING}-int8"


def _uma_vez[T](criar: Callable[[], T]) -> Callable[[], T]:
    """Como lru_cache, mas com trava: duas threads nunca carregam o mesmo modelo."""
    trava, pronto = threading.Lock(), []

    def obter() -> T:
        if not pronto:
            with trava:
                if not pronto:
                    pronto.append(criar())
        return pronto[0]

    return obter


@_uma_vez
def _embedding() -> TextEmbedding:
    TextEmbedding.add_custom_model(
        model=_LOCAL,
        pooling=PoolingType.MEAN,
        normalization=True,
        sources=ModelSource(hf=config.MODELO_EMBEDDING),
        dim=config.DIM_EMBEDDING,
        model_file="onnx/model_qint8_avx512_vnni.onnx",
    )
    return TextEmbedding(model_name=_LOCAL, cache_dir=str(config.MODELOS))


@_uma_vez
def _reranker() -> TextCrossEncoder:
    return TextCrossEncoder(model_name=config.MODELO_RERANKER, cache_dir=str(config.MODELOS))


# O E5 foi treinado com estes prefixos; sem eles a similaridade degrada.
def embutir_trechos(textos: Iterable[str], lote: int = 32) -> Iterable[np.ndarray]:
    return _embedding().embed((f"passage: {t}" for t in textos), batch_size=lote)


def embutir_pergunta(pergunta: str) -> np.ndarray:
    return next(iter(_embedding().embed([f"query: {pergunta}"])))


def reordenar(pergunta: str, textos: list[str]) -> list[float]:
    return list(_reranker().rerank(pergunta, textos, batch_size=8))
