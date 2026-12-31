"""Itens coletados, com o alvo da previsão: o desconto do preço vencedor sobre o estimado."""

import json
from pathlib import Path

SAIDA = Path(__file__).parents[2] / "data" / "precos"


def itens(parte: str) -> list[dict]:
    # A coleta pode vir em vários arquivos, como treino.jsonl e treino_04.jsonl, com pregões repetidos entre eles
    linhas = (json.loads(x) for a in sorted(SAIDA.glob(f"{parte}*.jsonl")) for x in a.open())
    lista = []
    for p in {p["id"]: p for p in linhas}.values():
        for i in p.pop("itens"):
            # Desconto fora de -50% a 100% é erro de digitação ou de unidade. Fica no limite, em vez de sair da conta
            desconto = max(-0.5, 1 - i["vencedor"] / i["valorUnitarioEstimado"])
            lista.append(p | i | {"desconto": desconto, "descricao": i["descricao"] or ""})
    return lista
