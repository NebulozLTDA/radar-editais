"""Busca por trechos: BM25, densa, híbrida (RRF) e híbrida com reranker."""

import re
from dataclasses import dataclass
from typing import Literal, get_args

from . import banco, modelos

Metodo = Literal["capa", "bm25", "bm25+capa", "densa", "hibrida", "hibrida+capa", "hibrida+capa+rerank"]
METODOS: tuple[Metodo, ...] = get_args(Metodo)
K1, B = 1.2, 0.75
RRF = 60


@dataclass
class Achado:
    id: int
    edital_id: str
    doc: int
    tipo: str
    pagina: int
    texto: str
    nota: float


# Com `edital`, o IDF continua sendo o do acervo: é estimado em mais texto.
_BM25 = f"""
with q as (select distinct lexeme from unnest(to_tsvector('pt', %(q)s))),
     idf as (select f.lexema, ln(1 + (c.n - f.df + 0.5) / (f.df + 0.5)) w, c.media
             from frequencia f join q on q.lexeme = f.lexema, corpus c)
select t.id, sum(i.w * p.tf * {K1 + 1} / (p.tf + {K1} * (1 - {B} + {B} * t.n_termos / i.media))) nota
from idf i join termos p using (lexema) join trechos t on t.id = p.trecho_id
where %(edital)s::text is null or t.edital_id = %(edital)s
group by t.id order by nota desc, t.id limit %(k)s"""

# Exata: o CTE materializado filtra pelo edital antes de ordenar. Com HNSW o filtro
# seria aplicado depois da busca aproximada e poderia devolver menos que k.
_DENSA_EDITAL = """
with e as materialized (select id, vetor from trechos where edital_id = %(edital)s and vetor is not null)
select id, 1 - (vetor <=> %(v)s) nota from e order by vetor <=> %(v)s limit %(k)s"""
_DENSA_ACERVO = """
select id, 1 - (vetor <=> %(v)s) nota from trechos where vetor is not null
order by vetor <=> %(v)s limit %(k)s"""

# Prazo, processo e valor costumam estar na capa, em tabelas curtas que perdem para cláusulas
# longas sobre o mesmo tema. A capa entra na fusão como uma lista a mais, na ordem de leitura.
_CAPA = """
select id, 1.0 / row_number() over (order by (tipo <> 'Edital'), pagina, doc, ordem) nota
from trechos where edital_id = %(edital)s and pagina <= 2
order by nota desc limit %(k)s"""


def fundir[T: (int, str)](*listas: list[T], k: int = RRF) -> list[tuple[T, float]]:
    """Reciprocal Rank Fusion: combina posições, sem precisar calibrar as notas."""
    notas: dict[T, float] = {}
    for lista in listas:
        for pos, i in enumerate(lista, 1):
            notas[i] = notas.get(i, 0.0) + 1 / (k + pos)
    return sorted(notas.items(), key=lambda x: (-x[1], x[0]))


def buscar(
    pergunta: str, edital: str | None = None, k: int = 5,
    metodo: Metodo = "hibrida+capa", candidatos: int = 50, para_reranker: int = 20,
    exige: re.Pattern[str] | None = None,
) -> list[Achado]:
    """Os `k` melhores trechos. `exige` descarta trechos sem o padrão (ex.: um valor em reais)."""
    sinais = set(metodo.split("+"))
    reordena = "rerank" in sinais
    with banco.pool().connection() as c:
        listas: list[list[tuple[int, float]]] = []
        n = k if metodo in ("capa", "bm25", "densa") and not exige else max(candidatos, k)
        if sinais & {"bm25", "hibrida"}:
            listas.append(c.execute(_BM25, {"q": pergunta, "edital": edital, "k": n}).fetchall())
        if sinais & {"densa", "hibrida"}:
            v = modelos.embutir_pergunta(pergunta)
            c.execute("set local hnsw.ef_search = 100")
            sql = _DENSA_EDITAL if edital else _DENSA_ACERVO
            listas.append(c.execute(sql, {"v": v, "edital": edital, "k": n}).fetchall())
        if "capa" in sinais and edital:
            listas.append(c.execute(_CAPA, {"edital": edital, "k": min(n, 12 if exige else 6)}).fetchall())
        if not listas:
            raise ValueError("a busca só pela capa precisa de um edital")
        notas = listas[0] if len(listas) == 1 else fundir(*([i for i, _ in x] for x in listas))
        corte = max(k, para_reranker) if reordena else k
        if not exige:
            notas = notas[:corte]
        linhas = {r[0]: r for r in c.execute(
            "select id, edital_id, doc, tipo, pagina, texto from trechos where id = any(%s)",
            ([i for i, _ in notas],))}
    achados = [Achado(*linhas[i], nota=float(s)) for i, s in notas]
    if exige:
        achados = [a for a in achados if exige.search(a.texto)][:corte]
    if reordena and achados:
        for a, s in zip(achados, modelos.reordenar(pergunta, [a.texto for a in achados]), strict=True):
            a.nota = float(s)
        achados.sort(key=lambda a: -a.nota)
    return achados[:k]


@dataclass
class EditalAchado:
    id: str
    objeto: str
    orgao: str
    uf: str | None
    nota: float
    pagina: int | None  # do trecho que mais combina com a pergunta
    trecho: str | None


_OBJETO_TEXTO = """
with q as (select to_tsquery('pt', string_agg(quote_literal(lexeme), ' | ')) q from unnest(to_tsvector('pt', %(q)s)))
select e.id from editais e, q where to_tsvector('pt', e.objeto) @@ q.q
order by ts_rank(to_tsvector('pt', e.objeto), q.q) desc, e.id limit %(k)s"""
_OBJETO_DENSA = "select id from editais where vetor is not null order by vetor <=> %(v)s limit %(k)s"


def buscar_editais(pergunta: str, k: int = 10, sinais: tuple[str, ...] = ("objeto", "trechos")) -> list[EditalAchado]:
    """Os `k` editais que mais combinam: o objeto da contratação e o melhor trecho de cada um."""
    listas: list[list[str]] = []
    melhor: dict[str, Achado] = {}
    if "objeto" in sinais:
        v = modelos.embutir_pergunta(pergunta)
        with banco.pool().connection() as c:
            for sql in (_OBJETO_TEXTO, _OBJETO_DENSA):
                listas.append([r[0] for r in c.execute(sql, {"q": pergunta, "v": v, "k": 50})])
    if "trechos" in sinais:
        for metodo in ("bm25", "densa"):
            lista: dict[str, None] = {}
            for a in buscar(pergunta, k=100, metodo=metodo):
                lista.setdefault(a.edital_id)
                melhor.setdefault(a.edital_id, a)
            listas.append(list(lista))
    notas = fundir(*listas)[:k]
    with banco.pool().connection() as c:
        dados = {r[0]: r for r in c.execute(
            "select id, objeto, orgao, uf from editais where id = any(%s)", ([i for i, _ in notas],))}
    return [EditalAchado(*dados[i], nota=s, pagina=m.pagina if (m := melhor.get(i)) else None,
                         trecho=m.texto if m else None) for i, s in notas]
