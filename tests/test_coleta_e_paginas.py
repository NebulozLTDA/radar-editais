import io
import zipfile

from radar_editais import paginas
from radar_editais.pncp import extrair_pdfs


def _zip(**arquivos: bytes) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for nome, corpo in arquivos.items():
            z.writestr(nome.replace("_", "."), corpo)
    return b.getvalue()


def test_extrair_pdfs():
    assert extrair_pdfs(b"%PDF-1.7 a") == [b"%PDF-1.7 a"]
    assert extrair_pdfs(b"<html>") == []
    assert extrair_pdfs(b"PK\x03\x04 corrompido") == []
    z = _zip(anexo_pdf=b"%PDF anexo", edital_pdf=b"%PDF edital", nota_txt=b"x", falso_pdf=b"nada")
    assert extrair_pdfs(z) == [b"%PDF edital", b"%PDF anexo"]


def test_cabecalho_repetido_sai_mas_a_primeira_ocorrencia_fica():
    pgs = [f"Processo 123/2026 - fl. {i}\ntexto próprio {'abc'[i % 3] * (i + 1)}" for i in range(10)]
    saida = paginas.remover_repetidas(pgs)
    assert saida[0].startswith("Processo 123/2026")
    assert all("Processo" not in p for p in saida[1:])
    assert all("texto próprio" in p for p in saida)


def test_cortar_cobre_o_texto_inteiro_e_respeita_o_tamanho():
    palavras = [f"palavra{i}" for i in range(1500)]
    partes = paginas.cortar(" ".join(palavras), alvo=1000, sobreposicao=150)
    assert len(partes) > 1
    assert all(len(p) <= 1300 for p in partes)
    juntas = {w for p in partes for w in p.split()}
    assert set(palavras) <= juntas


def test_cortar_casos_limite():
    assert paginas.cortar("") == []
    assert paginas.cortar("curto") == ["curto"]
    assert "".join(paginas.cortar("x" * 5000)).count("x") >= 5000


def _doc(n, texto, titulo="Edital", publicado="2026-12-01", tipo="Edital"):
    return {"doc": n, "tipo": tipo, "titulo": titulo, "publicado": publicado, "paginas": [texto]}


def test_so_a_versao_vigente_do_edital_fica():
    corpo = "\n".join(f"cláusula número {i} com texto comum às duas versões" for i in range(20))
    velho, novo = corpo + "\nprazo para propostas: 10/12/2026", corpo + "\nprazo para propostas: 29/12/2026"
    capa = "certidão de publicação do edital no portal nacional"

    docs = [_doc(0, velho), _doc(1, novo, publicado="2026-12-15"), _doc(2, capa), _doc(3, corpo, tipo="Termo de Referência")]
    assert [d["doc"] for d in paginas.vigentes(docs)] == [1, 2, 3]

    # Republicação enviada um minuto antes do original.
    docs = [_doc(0, novo, "EDITAL 22 - REPUB.pdf", "2026-12-07T18:31"), _doc(1, velho, "EDITAL 22.pdf", "2026-12-07T18:32")]
    assert [d["doc"] for d in paginas.vigentes(docs)] == [0]


def test_documentos_sem_texto_nao_se_eliminam():
    assert len(paginas.vigentes([_doc(0, ""), _doc(1, "")])) == 2
