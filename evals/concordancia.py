"""O acordo entre a regra e o LLM indica quando confiar na resposta?

Compara dois arquivos --detalhes de evals/extracao.py:
uv run python evals/concordancia.py data/teste_regra.jsonl data/teste_local.jsonl
"""

import json
import sys
from collections import Counter
from pathlib import Path

from radar_editais.agentes import iguais


def ler(caminho: str) -> dict:
    linhas = (json.loads(x) for x in Path(caminho).read_text().splitlines())
    return {(x["edital"], x["campo"]): x for x in linhas}


def comparar(a: dict, b: dict) -> dict[str, Counter]:
    r: dict[str, Counter] = {
        "concordam": Counter(),
        "discordam": Counter(),
        "só a primeira": Counter(),
        "só a segunda": Counter(),
        "nenhuma": Counter(),
    }
    for chave in a.keys() & b.keys():
        x, y = a[chave], b[chave]
        if x["valor"] and y["valor"]:
            grupo = "concordam" if iguais(chave[1], x["valor"], y["valor"]) else "discordam"
        else:
            grupo = "só a primeira" if x["valor"] else "só a segunda" if y["valor"] else "nenhuma"
        r[grupo].update(n=1, primeira=x["caso"] in ("certa", "abstencao"), segunda=y["caso"] in ("certa", "abstencao"))
    return r


if __name__ == "__main__":
    for grupo, c in comparar(ler(sys.argv[1]), ler(sys.argv[2])).items():
        if c["n"]:
            n = c["n"]
            print(f"{grupo:14s} {n:3d} casos | primeira certa {c['primeira']}/{n} | segunda certa {c['segunda']}/{n}")
