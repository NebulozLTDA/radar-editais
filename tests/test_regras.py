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


CONAMA = "limites máximos de ruídos fixados nas Resoluções CONAMA n° 1, de 11/02/1993"


@pytest.mark.parametrize("norma", [
    CONAMA, "limites da Resolução nº 1, de 11/02/93", "limite da Portaria nº 3.214, de 8 de junho de 1978",
    "limite de faturamento da LC nº 123, de 14/12/2006", "abertura conforme a Lei nº 14.133, de 1º de abril de 2021"])
def test_data_de_norma_antiga_nao_e_prazo(norma):
    assert extrair([norma], "prazo_propostas") is None
    r = extrair([norma, CAPA], "prazo_propostas")
    assert (r.valor, r.indice) == ("18/12/2026 08:01", 1)
    r = extrair([f"{norma}. Propostas até 18/12/2026 às 9h"], "prazo_propostas")
    assert r.valor == "18/12/2026 09:00"
    assert r.citacao.endswith("Propostas até 18/12/2026")


@pytest.mark.parametrize("data", ["1 º de dezembro de 2026", "01/12/0026"])
def test_prazo_com_grafia_incomum_nao_quebra(data):
    r = extrair([f"abertura em {data}, às 9h"], "prazo_propostas")
    assert (r.valor, r.citacao) == ("01/12/2026 09:00", f"abertura em {data}")


def test_prazo_com_ponto_no_ano():
    capa = "ABERTURA DA SESSÃO: 18 DE DEZEMBRO DE 2.026, ÀS 09H. DOTAÇÃO ORÇAMENTÁRIA •Unidade: 02.05.00"
    r = extrair([capa], "prazo_propostas")
    assert (r.valor, r.citacao) == ("18/12/2026 09:00", "ABERTURA DA SESSÃO: 18 DE DEZEMBRO DE 2.026")


@pytest.mark.parametrize("limite", [
    "itens cujo valor total seja de até R$ 80.000,00",
    "valor total inferior a R$ 80.000,00",
    "quando o valor estimado supera R$ 80.000,00",
    "contratos de valor global superior a R$ 200.000,00",
    "se o valor total ultrapassar R$ 80.000,00",
    "valor estimado não excedente a R$ 80.000,00",
    "valor máximo mensal de R$ 17.100,00",
    "valor máximo unitário: R$ 12,50",
    "valor máximo individual de R$ 17.100,00",
    "valor máximo aceitável para cada item: R$ 12,50"])
def test_limite_ou_parcela_nao_e_valor_total(limite):
    assert extrair([limite], "valor_total") is None
    r = extrair([limite, CAPA], "valor_total")
    assert (r.valor, r.indice) == ("437.794,36", 1)
    # o certo pode vir depois do errado, no mesmo trecho
    r = extrair([f"{limite}. Valor total da contratação: R$ 437.794,36"], "valor_total")
    assert (r.valor, r.citacao) == ("437.794,36", "Valor total da contratação: R$ 437.794,36")


def test_palavra_de_limite_longe_do_valor_nao_atrapalha():
    r = extrair(["Propostas até 18/12/2026. Valor total estimado: R$ 437.794,36, em até 12 parcelas"], "valor_total")
    assert r.valor == "437.794,36"
