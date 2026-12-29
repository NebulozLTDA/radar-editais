"""Grava o acerto da regra em cada campo de cada edital de ajuste, no formato do Portão de Qualidade.

uv run --no-project python evals/portao/casos.py casos.jsonl

Só usa a biblioteca padrão: roda em segundos, sem banco e sem modelo.
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "src"))
from radar_editais import regras


def numero(t: str) -> str:
    return re.sub(r"\W", "", t.lower()).lstrip("0")


def confere(campo: str, valor: str | None, esperado: str | float | None) -> bool:
    """Compara sem usar o código do Radar, para que uma mudança nele não mude também a régua."""
    if valor is None or esperado is None:
        return valor is esperado
    if campo == "valor_total":
        n = valor.replace(".", "").replace(",", ".")
        # O PNCP soma itens arredondados. Um valor que nem é número conta como erro
        return bool(re.fullmatch(r"\d+(\.\d+)?", n)) and abs(float(n) - esperado) <= 0.005 * esperado
    if campo == "prazo_propostas":
        return valor[:10] == esperado
    if campo == "processo":
        return numero(valor) == numero(esperado)
    return valor.lower() == esperado


def main() -> None:
    editais = (Path(__file__).parent / "editais.jsonl").read_text(encoding="utf-8").splitlines()
    with open(sys.argv[1], "w", encoding="utf-8") as saida:
        for e in map(json.loads, editais):
            for campo, esperado in e["esperado"].items():
                r = regras.extrair(e["trechos"], campo)
                acertou = confere(campo, r and r.valor, esperado)
                saida.write(json.dumps({"caso": f"{e['id']}/{campo}", "grupo": e["id"], "acerto": int(acertou)}) + "\n")


if __name__ == "__main__":
    main()
