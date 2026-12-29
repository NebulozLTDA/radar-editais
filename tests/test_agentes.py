from datetime import datetime

import pytest

from radar_editais import agentes
from radar_editais.agentes import CAMPOS, Extracao, Fato, Perfil, Reprovado, aplicar_criterios, verificar
from radar_editais.busca import Achado
from radar_editais.llm import SemResposta, Uso

CAPA = Achado(1, "e", 0, "Edital", 1,
              "VALOR TOTAL DA CONTRATAÇÃO\nR$ 437.794,36\nDATA DA SESSÃO\nDia 20/01/2027 às 08h\nModo: Aberto", 1.0)
OUTRO = Achado(2, "e", 0, "Edital", 9, "A multa será de R$ 500,00.", 0.5)


@pytest.mark.parametrize(("campo", "e", "motivo"), [
    ("valor_total", Extracao(trecho=1, citacao="valor total da contratacao R$ 437.794,36", valor="437.794,36"), None),
    ("valor_total", Extracao(trecho=1, citacao="R$ 437.794,36", valor="437.794,63"), "a citação não contém o valor"),
    ("valor_total", Extracao(trecho=2, citacao="R$ 437.794,36", valor="437.794,36"), "a citação não existe no trecho"),
    ("valor_total", Extracao(trecho=7, citacao="R$ 437.794,36", valor="437.794,36"), "trecho inexistente"),
    ("prazo_propostas", Extracao(trecho=1, citacao="Dia 20/01/2027 às 08h", valor="20/01/2027 08h"), None),
    ("prazo_propostas", Extracao(trecho=1, citacao="Dia 20/01/2027", valor="21/01/2027"), "a citação não contém a data"),
    ("modo_disputa", Extracao(trecho=1, citacao="Modo: Aberto", valor="Aberto"), None),
    ("modo_disputa", Extracao(trecho=1, citacao="Modo: Aberto", valor="livre"), "opção inválida"),
])
def test_verificador(campo, e, motivo):
    if motivo:
        with pytest.raises(Reprovado, match=motivo):
            verificar(CAMPOS[campo], e, [CAPA, OUTRO])
    else:
        verificar(CAMPOS[campo], e, [CAPA, OUTRO])


def test_exclusividade_exige_prova_sobre_o_assunto():
    t = "O licitante responsabiliza-se exclusiva e formalmente. PARTICIPAÇÃO EXCLUSIVA ME/EPP: NÃO"
    ev = [Achado(1, "e", 0, "Edital", 1, t, 1.0)]
    campo = CAMPOS["exclusivo_me_epp"]
    with pytest.raises(Reprovado, match="inclua o rótulo"):
        verificar(campo, Extracao(trecho=1, citacao="responsabiliza-se exclusiva e formalmente", valor="sim"), ev)
    assert verificar(campo, Extracao(trecho=1, citacao="PARTICIPAÇÃO EXCLUSIVA ME/EPP: NÃO", valor="não"), ev) == "não"


def test_valor_sai_normalizado():
    t = "Recebimento: De 25/11/2026 até 10/12/2026 às 08h00min. Total R$ 1.234,50"
    ev = [Achado(1, "e", 0, "Edital", 1, t, 1.0)]
    r = verificar(CAMPOS["prazo_propostas"], Extracao(trecho=1, citacao=t, valor="25/11/2026 até 10/12/2026 às 08h00min"), ev)
    assert r == "10/12/2026 08:00"
    e = Extracao(trecho=1, citacao="Total R$ 1.234,50", valor="R$ 1234,50")
    assert verificar(CAMPOS["valor_total"], e, ev) == "1.234,50"
    assert verificar(CAMPOS["modo_disputa"], Extracao(trecho=1, citacao="Total", valor="ABERTO"), ev) == "aberto"


@pytest.mark.parametrize(("texto", "motivo"), [
    ("ABERTURA E ENCERRAMENTO: Início do recebimento: 09/12/2026 às 08h", "essa é a data de início do recebimento"),
    ("propostas a partir de 09/12/2026", "essa é a data de início do recebimento"),
    ("Início: 01/12/2026. Limite para envio: 09/12/2026 às 08h", None),
    ("Início da sessão pública: 09/12/2026", None),
    ("08h /\n09/12/2026\nINÍCIO DO RECEBIMENTO\n09h /\n21/12/2026\nFIM DO RECEBIMENTO", "essa é a data de início"),
    ("08h /\n01/12/2026\nINÍCIO DO RECEBIMENTO\n09h /\n09/12/2026\nFIM DO RECEBIMENTO", None),
])
def test_data_de_inicio_nao_serve_como_prazo(texto, motivo):
    citacao = "09/12/2026" if "/\n" in texto else texto
    e, ev = Extracao(trecho=1, citacao=citacao, valor="09/12/2026"), [Achado(1, "e", 0, "Edital", 1, texto, 1.0)]
    if motivo:
        with pytest.raises(Reprovado, match=motivo):
            verificar(CAMPOS["prazo_propostas"], e, ev)
    else:
        assert verificar(CAMPOS["prazo_propostas"], e, ev).startswith("09/12/2026")


@pytest.mark.parametrize("valor", ["11/02/1993", "11/02/93"])
def test_data_de_norma_antiga_nao_serve_como_prazo(valor):
    t = f"limites máximos de ruídos fixados nas Resoluções CONAMA n° 1, de {valor}"
    with pytest.raises(Reprovado, match="antiga demais"):
        verificar(CAMPOS["prazo_propostas"], Extracao(trecho=1, citacao=t, valor=valor),
                  [Achado(1, "e", 0, "Edital", 1, t, 1.0)])


class Roteiro:
    """LLM de mentira que devolve respostas prontas e guarda o que recebeu."""

    nome = "roteiro"

    def __init__(self, *respostas):
        self.respostas, self.pedidos = list(respostas), []

    def estruturar(self, sistema, pedido, esquema):
        self.pedidos.append(pedido)
        r = self.respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r, Uso(10, 5, 0.1)


@pytest.fixture
def busca_fixa(monkeypatch):
    ks = []
    monkeypatch.setattr(agentes, "buscar", lambda q, e, k, metodo, exige: ks.append(k) or [CAPA, OUTRO])
    return ks


CERTA = Extracao(trecho=1, citacao="R$ 437.794,36", valor="437.794,36")
ERRADA = Extracao(trecho=2, citacao="R$ 437.794,36", valor="437.794,36")
NADA = Extracao(trecho=0, citacao="", valor="")


def test_reprovado_volta_ao_extrator_com_o_motivo_e_mais_trechos(busca_fixa):
    llm = Roteiro(ERRADA, CERTA)
    fato, usos = agentes.extrair_por_llm(llm, "e", "valor_total")
    assert (fato.situacao, fato.valor, fato.pagina, fato.tentativas) == ("verificado", "437.794,36", 1, 2)
    assert busca_fixa == [3, 6]
    assert "recusada: a citação não existe no trecho" in llm.pedidos[1]
    assert len(usos) == 2


@pytest.mark.parametrize(("respostas", "situacao"), [
    ((ERRADA, ERRADA), "nao_verificado"), ((NADA, NADA), "nao_consta"),
    ((SemResposta("max_tokens"), SemResposta("max_tokens")), "nao_verificado")])
def test_sem_prova_nao_ha_valor(busca_fixa, respostas, situacao):
    fato, _ = agentes.extrair_por_llm(Roteiro(*respostas), "e", "valor_total")
    assert (fato.situacao, fato.valor) == (situacao, None)


def _fatos(**valores):
    return {k: Fato(k, "verificado" if v else "nao_consta", v) for k, v in valores.items()}


def test_criterios():
    hoje = datetime(2027, 1, 10)
    bons = _fatos(prazo_propostas="20/01/2027 08h", valor_total="437.794,36", exclusivo_me_epp="não")
    assert aplicar_criterios(bons, Perfil("x"), "SP", hoje) == ([], [])
    imp, _ = aplicar_criterios(bons, Perfil("x", ufs=["RJ"], valor_max=1000), "SP", hoje)
    assert len(imp) == 2
    imp, _ = aplicar_criterios(bons, Perfil("x", dias_minimos=15), "SP", hoje)
    assert "faltam 10 dias" in imp[0]
    imp, _ = aplicar_criterios(bons, Perfil("x"), "SP", datetime(2027, 2, 1))
    assert "prazo encerrado" in imp[0]
    exclusivo = {**bons, **_fatos(exclusivo_me_epp="sim")}
    imp, pend = aplicar_criterios(exclusivo, Perfil("x"), "SP", hoje)
    assert imp == []
    assert "exclusivo para ME/EPP" in pend[0]
    assert aplicar_criterios(exclusivo, Perfil("x", porte="ME"), "SP", hoje) == ([], [])


@pytest.mark.parametrize(("llm", "regra", "valor", "acordo"), [
    ("1.000,00", "1000,00", "1.000,00", True), ("1.000,00", "2.000,00", "1.000,00", False),
    ("1.000,00", None, "1.000,00", False), (None, "2.000,00", "2.000,00", False), (None, None, None, None)])
def test_dois_leitores(llm, regra, valor, acordo):
    a, b = (_fatos(valor_total=v)["valor_total"] for v in (llm, regra))
    r = agentes.combinar(a, b)
    assert (r.valor, r.acordo) == (valor, acordo)


def test_leitores_em_desacordo_nao_impedem():
    f = Fato("valor_total", "verificado", "5.000,00", pagina=3, acordo=False, motivo="a regra leu 9,00 (p. 7)")
    imp, pend = aplicar_criterios({"valor_total": f}, Perfil("x", valor_max=1), "SP", datetime(2027, 1, 1))
    assert imp == []
    assert "conferir 5.000,00 na página 3" in " ".join(pend)


def test_preco_de_item_e_numero_do_pregao_nao_passam():
    t = "Item 1 LITRO 7.200,00\nEDITAL DE PREGÃO ELETRÔNICO Nº 37/2026. " + "x " * 60 + "PROCESSO ADMINISTRATIVO: 99/2026"
    ev = [Achado(1, "e", 0, "Edital", 1, t, 1.0)]
    for campo, citacao, valor in (("valor_total", "LITRO 7.200,00", "7.200,00"),
                                  ("processo", "PREGÃO ELETRÔNICO Nº 37/2026", "37/2026")):
        with pytest.raises(Reprovado, match="rótulo"):
            verificar(CAMPOS[campo], Extracao(trecho=1, citacao=citacao, valor=valor), ev)
    assert verificar(CAMPOS["processo"], Extracao(trecho=1, citacao="99/2026", valor="99/2026"), ev) == "99/2026"


def test_fato_sem_prova_vira_pendencia_e_nunca_impedimento():
    imp, pend = aplicar_criterios(_fatos(prazo_propostas=None, valor_total=None, exclusivo_me_epp=None),
                       Perfil("x", valor_max=1), "SP", datetime(2030, 1, 1))
    assert imp == []
    assert len(pend) == 3


def test_prazo_sem_hora_vale_ate_o_fim_do_dia():
    fatos = {"prazo_propostas": Fato("prazo_propostas", "verificado", "20/01/2027")}
    perfil = Perfil("limpeza", dias_minimos=0)
    assert aplicar_criterios(fatos, perfil, "SP", datetime(2027, 1, 20, 15))[0] == []
    assert aplicar_criterios(fatos, perfil, "SP", datetime(2027, 1, 21, 0, 1))[0] == ["prazo encerrado em 20/01/2027"]
