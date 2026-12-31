"""Achar o edital certo no acervo inteiro.

A pergunta é a descrição de um item no PNCP; a resposta certa é o edital que o contém. É um piso:
outro edital que compre o mesmo produto conta como erro. E favorece a busca por palavras, porque a
descrição costuma estar no PDF com o mesmo texto.
uv run python evals/acervo.py --parte dev
"""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from extracao import parte

from radar_editais import banco, config
from radar_editais.busca import buscar_editais

SINAIS = {"objeto": ("objeto",), "trechos": ("trechos",), "objeto+trechos": ("objeto", "trechos")}


def perguntas(qual: str) -> list[tuple[str, str]]:
    with banco.pool().connection() as c:
        ids = [r[0] for r in c.execute("select distinct edital_id from trechos order by 1")]
    r = []
    for e in ids:
        if parte(e) != qual:
            continue
        itens = json.loads((config.BRUTOS / e / "itens.json").read_text())
        textos = sorted({" ".join((i["descricao"] or "").split())[:150] for i in itens}, key=len)
        if textos and len(textos[len(textos) // 2]) >= 15:
            r.append((textos[len(textos) // 2], e))  # a descrição de tamanho mediano
    return r


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--parte", choices=("dev", "teste"), default="dev")
    p.add_argument("--salvar", type=Path)
    a = p.parse_args()
    ps, saida = perguntas(a.parte), {}
    print(f"{len(ps)} perguntas")
    for nome, sinais in SINAIS.items():

        def posicao(x: tuple[str, str], sinais=sinais) -> int | None:
            ids = [e.id for e in buscar_editais(x[0], 10, sinais)]
            return ids.index(x[1]) + 1 if x[1] in ids else None

        with ThreadPoolExecutor(2) as ex:
            pos = list(ex.map(posicao, ps))
        saida[nome] = {f"acerto@{k}": round(float(np.mean([bool(x and x <= k) for x in pos])), 3) for k in (1, 5, 10)}
        print(f"{nome:15s}", saida[nome], flush=True)
    if a.salvar:
        a.salvar.write_text(json.dumps({"parte": a.parte, "perguntas": len(ps), "sinais": saida}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
