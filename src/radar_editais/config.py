"""Caminhos e parâmetros. Tudo que muda entre máquinas vem de variável de ambiente."""

import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
DADOS = Path(os.getenv("RADAR_DADOS", RAIZ / "data"))
BRUTOS = DADOS / "brutos"
PAGINAS = DADOS / "paginas"
MODELOS = DADOS / "modelos"
MANIFESTO = RAIZ / "evals" / "manifesto.json"

BANCO = os.getenv("RADAR_BANCO", "postgresql://radar:radar@localhost:5432/radar")

MODELO_EMBEDDING = "intfloat/multilingual-e5-small"
DIM_EMBEDDING = 384
MODELO_RERANKER = "BAAI/bge-reranker-v2-m3-int8"
