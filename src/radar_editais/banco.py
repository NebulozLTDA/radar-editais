"""Postgres: conexão, carga dos trechos e índices."""

import atexit
import json
import logging
from functools import lru_cache
from importlib.resources import files

import psycopg
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool

from . import config, modelos, paginas

log = logging.getLogger(__name__)


def criar_schema() -> None:
    with psycopg.connect(config.BANCO, autocommit=True) as c:
        c.execute(files(__package__).joinpath("schema.sql").read_text())


@lru_cache
def pool() -> ConnectionPool:
    p = ConnectionPool(config.BANCO, min_size=1, max_size=8, configure=register_vector, open=True)
    atexit.register(p.close)  # sem isto as threads do pool seguram a saída do processo
    return p


def carregar_textos() -> int:
    """Insere editais e trechos ainda ausentes e refaz as estatísticas do BM25."""
    novos = 0
    with psycopg.connect(config.BANCO) as c:
        existentes = {r[0] for r in c.execute("select id from editais")}
        for arq in sorted(config.PAGINAS.glob("*.json")):
            if arq.stem in existentes:
                continue
            meta = json.loads((config.BRUTOS / arq.stem / "meta.json").read_text())
            und = meta["unidadeOrgao"]
            c.execute(
                "insert into editais values (%s,%s,%s,%s,%s,%s,%s,%s)",
                (arq.stem, meta["objetoCompra"], meta["orgaoEntidade"]["razaoSocial"],
                 und.get("municipioNome"), und.get("ufSigla"), meta["valorTotalEstimado"],
                 meta["dataEncerramentoProposta"], json.dumps(meta, ensure_ascii=False)),
            )
            with c.cursor().copy(
                "copy trechos (edital_id, doc, tipo, pagina, ordem, texto) from stdin"
            ) as copia:
                for t in paginas.trechos_de(arq.stem):
                    copia.write_row((arq.stem, t.doc, t.tipo, t.pagina, t.ordem, t.texto))
            novos += 1
        if novos:
            _refazer_bm25(c)
    return novos


def _refazer_bm25(c: psycopg.Connection) -> None:
    c.execute("drop index if exists termos_lexema")
    c.execute("drop index if exists termos_trecho")
    c.execute("truncate termos, frequencia, corpus")
    c.execute("""insert into termos
        select u.lexeme, t.id, coalesce(array_length(u.positions, 1), 1)
        from trechos t, unnest(to_tsvector('pt', t.texto)) u""")
    c.execute("""update trechos t set n_termos = s.n
        from (select trecho_id, sum(tf) n from termos group by 1) s where s.trecho_id = t.id""")
    c.execute("insert into frequencia select lexema, count(*) from termos group by 1")
    c.execute("insert into corpus (n, media) select count(*), avg(n_termos) from trechos")
    c.execute("create index termos_lexema on termos (lexema) include (trecho_id, tf)")
    c.execute("create index termos_trecho on termos (trecho_id)")


def embutir_pendentes() -> int:
    """Calcula vetores que faltam, edital por edital (interrompível e retomável)."""
    total = 0
    with psycopg.connect(config.BANCO) as c:
        register_vector(c)
        pend = [r[0] for r in c.execute(
            "select edital_id from trechos where vetor is null group by 1 order by md5(edital_id)")]
        for n, edital in enumerate(pend, 1):
            linhas = c.execute(
                "select id, texto from trechos where edital_id=%s and vetor is null order by length(texto)",
                (edital,)).fetchall()
            vetores = modelos.embutir_trechos((t for _, t in linhas), lote=16)
            with c.cursor() as cur:
                cur.executemany("update trechos set vetor=%s where id=%s",
                                [(v, i) for (i, _), v in zip(linhas, vetores, strict=True)])
            c.commit()
            total += len(linhas)
            if n % 10 == 0:
                log.info("%d/%d editais, %d trechos", n, len(pend), total)
    return total


def embutir_objetos() -> int:
    with psycopg.connect(config.BANCO) as c:
        register_vector(c)
        linhas = c.execute("select id, objeto from editais where vetor is null").fetchall()
        vetores = modelos.embutir_trechos((o for _, o in linhas), lote=16)
        with c.cursor() as cur:
            cur.executemany("update editais set vetor=%s where id=%s",
                            [(v, i) for (i, _), v in zip(linhas, vetores, strict=True)])
    return len(linhas)


def indexar_vetores() -> None:
    """HNSW só para a busca no acervo inteiro. Dentro de um edital a busca é exata."""
    with psycopg.connect(config.BANCO, autocommit=True) as c:
        c.execute("set maintenance_work_mem='1GB'")
        c.execute("create index if not exists trechos_hnsw on trechos using hnsw (vetor vector_cosine_ops)")
        c.execute("analyze")
