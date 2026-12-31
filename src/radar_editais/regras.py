"""Extração por expressão regular: rápida, barata e com citação.

Decide sozinha os campos de vocabulário fechado, em que acerta mais que o LLM. Nos demais é a
linha de base que o LLM precisa superar (evals/extracao.py).
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime

from . import formatos

CAMPOS = ("valor_total", "prazo_propostas", "processo", "modo_disputa", "registro_de_precos")
INICIO = 6000  # caracteres: a capa e o preâmbulo
LEI_DO_PNCP = date(2021, 4, 1)  # a Lei 14.133 criou o PNCP: nenhum edital de lá tem prazo até esse dia


@dataclass(frozen=True)
class Resposta:
    valor: str
    citacao: str | None
    indice: int | None  # posição do trecho na lista recebida


_VALOR = re.compile(r"valor\s+(?:total|global|m[áa]ximo|estimado)[^$]{0,120}?R\$\s*([\d.]+,\d{2})", re.I)
# "Itens de valor total até R$ 80.000,00" é limite de lei, e "valor máximo mensal" é parcela: nenhum é o total
_LIMITE_OU_PARCELA = re.compile(
    r"\bat[ée]\b|inferior|supera|superior|ultrapass|exced|mensal|individual|unit[áa]rio|cada\s+item", re.I)
_ROTULO_DATA = re.compile(r"sess[ãa]o|abertura|limite|t[ée]rmino|fim|encerramento", re.I)
_PROCESSO = re.compile(
    r"processo(?:\s+(?:administrativo|licitat[óo]rio|de\s+compras?))*\s*(?:n\s?[ºo°.]*)?\s*:?\s*(\d[\d./-]{3,})", re.I)
_MODO = re.compile(r"modo\s+de\s+disputa[^.;]{0,40}?(aberto\s+e\s+fechado|fechado\s+e\s+aberto|aberto)", re.I)
_SRP = re.compile(r"registro\s+de\s+pre[çc]os", re.I)


def _primeiro(textos: list[str], achar: Callable[[str], tuple[str, str] | None]) -> Resposta | None:
    for i, t in enumerate(textos):
        if r := achar(t):
            return Resposta(r[0], re.sub(r"\s+", " ", r[1]).strip(), i)
    return None


def pode_ser_prazo(d: datetime) -> bool:
    """Data antiga perto de "limite" ou "abertura" é a de uma norma citada: "Resolução n° 1, de 11/02/1993"."""
    return d.date() > LEI_DO_PNCP


def _valor(t: str) -> tuple[str, str] | None:
    return next(((m[1], m[0]) for m in _VALOR.finditer(t) if not _LIMITE_OU_PARCELA.search(m[0])), None)


def _data(t: str) -> tuple[str, str] | None:
    for m in _ROTULO_DATA.finditer(t):
        janela = t[m.end(): m.end() + 150]
        for d, fim in formatos.datas_com_fim(janela):
            if pode_ser_prazo(d):
                return formatos.escrever_data(d), t[m.start(): m.end() + fim]
    return None


def extrair(textos: list[str], campo: str) -> Resposta | None:
    """`textos` são os trechos do edital em ordem de leitura."""
    if campo == "valor_total":
        return _primeiro(textos, _valor)
    if campo == "prazo_propostas":
        return _primeiro(textos, _data)
    if campo == "processo":
        return _primeiro(textos, lambda t: (m[1].rstrip("./-"), m[0]) if (m := _PROCESSO.search(t)) else None)
    if campo == "modo_disputa":
        return _primeiro(
            textos, lambda t: (re.sub(r"\s+", " ", m[1].lower()), m[0]) if (m := _MODO.search(t)) else None)
    if campo == "registro_de_precos":
        inicio, n = [], 0
        for t in textos:
            if n >= INICIO:
                break
            inicio.append(t[: INICIO - n])
            n += len(t)
        r = _primeiro(inicio, lambda t: ("sim", m[0]) if (m := _SRP.search(t)) else None)
        return r or (Resposta("não", None, None) if inicio else None)
    raise KeyError(campo)
