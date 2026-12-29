import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "evals" / "portao"))
import casos
import preparar


@pytest.mark.parametrize(("campo", "valor", "esperado", "certo"), [
    ("valor_total", "1.004,00", 1000.0, True), ("valor_total", "1.006,00", 1000.0, False),
    ("valor_total", ".", 1000.0, False), ("valor_total", None, None, True), ("valor_total", "1,00", None, False),
    ("prazo_propostas", "15/12/2026 08:59", "15/12/2026", True), ("prazo_propostas", None, "15/12/2026", False),
    ("processo", "0139/2026", "139/2026", True), ("modo_disputa", "Aberto", "aberto", True)])
def test_confere(campo, valor, esperado, certo):
    assert casos.confere(campo, valor, esperado) is certo


@pytest.mark.parametrize(("texto", "coberto"), [
    ("CPF 123.456.789-09", "CPF 000.000.000-00"), ("CPF: 12345678909", "CPF: 00000000000"),
    ("maria.silva@org.gov.br", "xxxxx.xxxxx@xxx.xxx.xx"), ("(63) 98765-4321", "(00) 00000-0000"),
    ("Fone 3213-4567", "Fone 0000-0000"), ("matrícula nº 4521", "matrícula nº 0000"),
    ("Processo 1234-2026, R$ 1.234,56, em 15/12/2026", "Processo 1234-2026, R$ 1.234,56, em 15/12/2026")])
def test_mascarar(texto, coberto):
    assert preparar.mascarar(texto) == coberto


def test_dados_publicados_estao_mascarados():
    linhas = preparar.SAIDA.read_text(encoding="utf-8").splitlines()
    textos = [t for e in map(json.loads, linhas) for t in e["trechos"]]
    assert len(linhas) == 65
    for t in textos:
        assert preparar.mascarar(t) == t, re.sub(r"\d", "9", t[:80])
