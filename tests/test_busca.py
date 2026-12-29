"""Integração com Postgres. Precisa de RADAR_BANCO_TESTE apontando para um banco vazio."""

import os

import numpy as np
import psycopg
import pytest
from pgvector.psycopg import register_vector

from radar_editais.busca import fundir

URL = os.getenv("RADAR_BANCO_TESTE")


def test_fundir_premia_quem_aparece_nas_duas_listas():
    assert fundir([1, 2, 3], [3, 4])[0][0] == 3
    assert fundir([]) == []


@pytest.fixture
def base(monkeypatch):
    if not URL:
        pytest.skip("defina RADAR_BANCO_TESTE")
    from radar_editais import banco, busca, config, modelos

    monkeypatch.setattr(config, "BANCO", URL)
    banco.pool.cache_clear()
    banco.criar_schema()
    textos = {
        "A": [(1, "PREGÃO ELETRÔNICO Processo 77/2026 Valor R$ 10,00"),
              (5, "O licitante enviará a proposta conforme a licitação."), (9, "Aquisição de cadeiras giratórias.")],
        "B": [(1, "Outro edital de cadeiras"), (3, "Prazo das propostas")],
    }
    eixo = np.eye(384, dtype=np.float32)
    with psycopg.connect(URL) as c:
        register_vector(c)
        c.execute("truncate editais cascade")
        n = 0
        for e, ts in textos.items():
            c.execute("insert into editais (id, objeto, orgao, meta, vetor) values (%s,%s,'o','{}',%s)",
                      (e, "Mobiliário escolar" if e == "A" else "Serviço de teleatendimento", eixo[2 if e == "A" else 7]))
            for pagina, t in ts:
                c.execute(
                    "insert into trechos (edital_id, doc, tipo, pagina, ordem, texto, vetor)"
                    " values (%s, 0, 'Edital', %s, 0, %s, %s)", (e, pagina, t, eixo[n]))
                n += 1
        banco._refazer_bm25(c)
    monkeypatch.setattr(modelos, "embutir_pergunta", lambda q: eixo[2])
    yield busca.buscar
    banco.pool().close()
    banco.pool.cache_clear()


def test_bm25_ignora_acento_e_respeita_o_edital(base):
    assert "giratórias" in base("cadeira giratoria", "A", 1, "bm25")[0].texto
    assert {a.edital_id for a in base("cadeiras", "B", 5, "bm25")} == {"B"}
    assert {a.edital_id for a in base("cadeiras", None, 5, "bm25")} == {"A", "B"}
    assert base("xyzabc", "A", 5, "bm25") == []


def test_densa_e_exata_dentro_do_edital(base):
    assert base("q", "A", 3, "densa")[0].pagina == 9
    assert len(base("q", "B", 5, "densa")) == 2


def test_capa_entra_mesmo_sem_termo_em_comum(base):
    assert 1 not in {a.pagina for a in base("licitação proposta", "A", 5, "bm25")}
    assert 1 in {a.pagina for a in base("licitação proposta", "A", 5, "hibrida+capa")}


def test_capa_sozinha_exige_edital(base):
    with pytest.raises(ValueError, match="edital"):
        base("q", None, 5, "capa")


def test_busca_no_acervo_devolve_editais_sem_repetir(base):
    from radar_editais.busca import buscar_editais

    r = buscar_editais("cadeiras", 5)
    assert sorted(e.id for e in r) == ["A", "B"]
    assert r[0].id == "A"
    assert (r[0].pagina, r[0].objeto) == (9, "Mobiliário escolar")
    # Nenhum trecho traz a palavra; só o objeto de B.
    assert base("teleatendimento", None, 5, "bm25") == []
    assert "B" in [e.id for e in buscar_editais("teleatendimento", 5)]
