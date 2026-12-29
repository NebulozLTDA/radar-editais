import pytest

from radar_editais.regras import extrair

CAPA = """PREGÃO ELETRÔNICO SRP Nº 45/2026 PROCESSO ADMINISTRATIVO Nº 115/2026
VALOR TOTAL ESTIMADO DA CONTRATAÇÃO: R$ 437.794,36
ABERTURA DA SESSÃO: 18/12/2026 às 08:01. MODO DE DISPUTA: Aberto e
Fechado"""


@pytest.mark.parametrize(("campo", "valor"), [
    ("valor_total", "437.794,36"), ("prazo_propostas", "18/12/2026 08:01"), ("processo", "115/2026"),
    ("modo_disputa", "aberto e fechado")])
def test_extrai_com_citacao(campo, valor):
    r = extrair(["texto sem nada", CAPA], campo)
    assert (r.valor, r.indice) == (valor, 1)
    assert r.citacao


def test_registro_de_precos():
    assert extrair(["Pregão para Registro de Preços"], "registro_de_precos").valor == "sim"
    r = extrair(["Pregão para compra", "x" * 7000, "ata de registro de preços"], "registro_de_precos")
    assert (r.valor, r.citacao) == ("não", None)
    assert extrair([], "registro_de_precos") is None


def test_sem_resposta():
    assert extrair(["orçamento sigiloso"], "valor_total") is None
