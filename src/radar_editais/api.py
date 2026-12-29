"""API HTTP. Suba com: uv run uvicorn radar_editais.api:app"""

import threading
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Path, Query
from pydantic import BaseModel, Field

from . import banco, llm
from .agentes import CAMPOS, Perfil, analisar
from .busca import buscar, buscar_editais

app = FastAPI(title="Radar de Editais")

IdEdital = Annotated[str, Path(pattern=r"^\d{14}-1-\d{6}-\d{4}$")]
Pergunta = Annotated[str, Query(min_length=3, max_length=300)]

_llm: llm.LLM | None = None
_trava = threading.Lock()


def obter_llm() -> llm.LLM:
    global _llm
    with _trava:
        if _llm is None:
            _llm = llm.criar()
        return _llm


class PedidoPerfil(BaseModel):
    ramo: str = Field(min_length=5, max_length=500)
    porte: Literal["ME", "EPP", "demais"] = "demais"
    ufs: list[Annotated[str, Field(pattern="^[A-Z]{2}$")]] = []
    valor_min: float = Field(0, ge=0)
    valor_max: float | None = Field(None, ge=0)
    dias_minimos: int = Field(3, ge=0, le=90)


class PedidoAnalise(BaseModel):
    perfil: PedidoPerfil | None = None
    campos: list[Literal[*CAMPOS]] | None = None


def _edital(edital: str) -> dict:
    with banco.pool().connection() as c:
        r = c.execute("select id, objeto, orgao, municipio, uf from editais where id=%s", (edital,)).fetchone()
    if not r:
        raise HTTPException(404, "edital não encontrado")
    return dict(zip(("id", "objeto", "orgao", "municipio", "uf"), r, strict=True))


@app.get("/saude")
def saude() -> dict:
    with banco.pool().connection() as c:
        editais, trechos = c.execute("select (select count(*) from editais), (select n from corpus)").fetchone()
    return {"editais": editais, "trechos": trechos}


@app.get("/busca")
def busca_acervo(q: Pergunta, k: Annotated[int, Query(ge=1, le=20)] = 10) -> list[dict]:
    """Acha editais no acervo inteiro."""
    return [vars(a) for a in buscar_editais(q, k)]


@app.get("/editais/{edital}")
def edital(edital: IdEdital) -> dict:
    return _edital(edital)


@app.get("/editais/{edital}/busca")
def busca_no_edital(edital: IdEdital, q: Pergunta, k: Annotated[int, Query(ge=1, le=20)] = 5) -> list[dict]:
    _edital(edital)
    return [vars(a) for a in buscar(q, edital, k, metodo="bm25+capa")]


@app.post("/editais/{edital}/analise")
def analise(edital: IdEdital, pedido: PedidoAnalise) -> dict:
    """Extrai os campos com citação e, se houver perfil, recomenda participar ou não."""
    info = _edital(edital)
    perfil = Perfil(**pedido.perfil.model_dump()) if pedido.perfil else None
    return {**analisar(obter_llm(), edital, perfil, pedido.campos), "objeto": info["objeto"]}
