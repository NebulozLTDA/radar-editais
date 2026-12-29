from datetime import datetime
from decimal import Decimal

import pytest

from radar_editais import formatos as f


@pytest.mark.parametrize(("texto", "esperado"), [
    ("R$ 1.234.567,89", "1234567.89"), ("1234,5", "1234.5"), ("1234.50", "1234.50"),
    ("1.234", "1234"), ("428.647,82 (quatrocentos)", "428647.82"), ("sigiloso", None), ("", None),
])
def test_ler_reais(texto, esperado):
    assert f.ler_reais(texto) == (Decimal(esperado) if esperado else None)


def test_padrao_valor_nao_casa_pedaco_de_outro_numero():
    p = f.padrao_valor(1234.5)
    assert p.search("total de R$ 1.234,50.")
    assert p.search("total de R$ 1234,50")
    assert not p.search("R$ 91.234,50")
    assert not p.search("R$ 1.234,509")


@pytest.mark.parametrize("texto", [
    "22/12/2026 às 09h00", "22 / 12 / 2026, às 9:00", "22.12.26 - 09h", "22 de dezembro de 2026, às 9h"])
def test_datas(texto):
    d = f.ler_data(texto)
    assert d == datetime(2026, 12, 22, 9)
    assert f.padrao_data(d).search(texto)


@pytest.mark.parametrize(("texto", "esperado"), [
    ("11/02/1993", datetime(1993, 2, 11)), ("11/02/93", datetime(1993, 2, 11)),
    ("8 de junho de 1978", datetime(1978, 6, 8)), ("1 º de dezembro de 2026", datetime(2026, 12, 1)),
    ("22/12/68", datetime(2068, 12, 22)),
    ("18 DE DEZEMBRO DE 2.026", datetime(2026, 12, 18)),
])
def test_padrao_data_acha_a_data_que_ler_data_leu(texto, esperado):
    assert f.ler_data(texto) == esperado
    assert f.padrao_data(esperado).search(texto)


def test_padrao_data_nao_troca_de_seculo():
    assert not f.padrao_data(datetime(1993, 2, 11)).search("11/02/2093")
    assert not f.padrao_data(datetime(2026, 12, 22)).search("22/12/1926")


def test_data_invalida_ou_ausente():
    assert f.ler_data("31/02/2026") is None
    assert f.ler_data("lei 14.133") is None
    assert f.ler_data("projeto/atividade 10.12.2.026") is None  # código orçamentário, não ano com ponto
    assert not f.padrao_data(datetime(2026, 12, 2)).search("22/12/2026")


def test_contem_valor_aceita_arredondamento_mas_nao_outro_valor():
    assert f.contem_valor("total: R$ 727.874,57", 727874.85)
    assert not f.contem_valor("total: R$ 750.000,00 e lei 14.133", 727874.85)
    assert not f.contem_valor("item 727874", 727874.85)


@pytest.mark.parametrize(("texto", "esperado"), [
    ("16h00m /\n01/12/2026\nINÍCIO DO RECEBIMENTO DAS PROPOSTAS NO SITE", "01/12/2026 16:00"),
    ("09h00m / 14/12/2026", "14/12/2026 09:00"),
    ("às 8:30 do dia 14 de dezembro de 2026", "14/12/2026 08:30"),
    ("Início 01/12/2026 08:00 Fim", "01/12/2026 08:00"),
    ("prazo: 14/12/2026", "14/12/2026"),
    ("14/12/2026, Lei nº 14.133/2021 art. 55", "14/12/2026"),
])
def test_hora_antes_depois_ou_ausente(texto, esperado):
    assert f.escrever_data(f.ler_data(texto)) == esperado


def test_datas_em_ordem_cada_uma_com_sua_hora():
    t = "De 25/11/2026 às 08:00 até 10/12/2026 às 09h30min"
    assert [f.escrever_data(d) for d in f.datas(t)] == ["25/11/2026 08:00", "10/12/2026 09:30"]
    assert f.datas("32/13/2026 e nada") == []
