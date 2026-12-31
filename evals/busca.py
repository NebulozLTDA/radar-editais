"""Mede a busca dentro de um edital contra evals/busca.jsonl.

    uv run python evals/busca.py --parte dev --metodos bm25 densa hibrida
    uv run python evals/busca.py --parte teste --metodos hibrida hibrida+rerank --amostra 120

Acerto@k = algum dos k trechos contém a resposta. Intervalos de 95% por bootstrap de
editais, não de perguntas: perguntas do mesmo edital não são independentes.
"""

import argparse
import json
import os
import random
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from radar_editais import banco, formatos
from radar_editais.busca import METODOS, buscar

AQUI = Path(__file__).parent


def com_vetor() -> set[str]:
    with banco.pool().connection() as c:
        return {r[0] for r in c.execute("select edital_id from trechos group by 1 having bool_and(vetor is not null)")}


def todos() -> set[str]:
    with banco.pool().connection() as c:
        return {r[0] for r in c.execute("select id from editais")}


# O extrator sabe o tipo de cada campo, então a busca pode exigir a forma da resposta.
EXIGE = {"valor": formatos.TEM_VALOR, "item": formatos.TEM_VALOR, "prazo": formatos.TEM_DATA, "processo": formatos.TEM_CODIGO}


def posicao(p: dict, metodo: str, k: int) -> tuple[int | None, float]:
    base, _, tipado = metodo.partition(":")
    t = time.perf_counter()
    achados = buscar(p["pergunta"], p["edital"], k, base, exige=EXIGE[p["campo"]] if tipado else None)
    ms = (time.perf_counter() - t) * 1000
    certos = {tuple(x) for x in p["relevantes"]}
    with banco.pool().connection() as c:
        ordem = dict(c.execute("select id, ordem from trechos where id = any(%s)", ([a.id for a in achados],)))
    for n, a in enumerate(achados, 1):
        if (a.doc, a.pagina, ordem[a.id]) in certos:
            return n, ms
    return None, ms


def ic(valores: list[float], grupos: list[str], n: int = 2000) -> tuple[float, float]:
    por = defaultdict(list)
    for v, g in zip(valores, grupos, strict=True):
        por[g].append(v)
    somas = np.array([[sum(v), len(v)] for v in por.values()])
    ix = np.random.default_rng(0).integers(0, len(somas), (n, len(somas)))
    s = somas[ix].sum(axis=1)
    a, b = np.percentile(s[:, 0] / s[:, 1], [2.5, 97.5])
    return float(a), float(b)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--parte", choices=("dev", "teste"), default="dev")
    p.add_argument(
        "--metodos", nargs="+", default=["bm25", "densa", "hibrida"], choices=[*METODOS, *(f"{m}:tipo" for m in METODOS)]
    )
    p.add_argument("--amostra", type=int, help="sorteia N perguntas (o reranker é lento em CPU)")
    p.add_argument("--k", type=int, default=10)
    p.add_argument("--salvar", type=Path)
    a = p.parse_args()

    # Sem vetores no banco dá para medir só os métodos de texto.
    prontos = com_vetor() if any("densa" in m or "hibrida" in m for m in a.metodos) else todos()
    perguntas = [json.loads(x) for x in Path(os.getenv("RADAR_GABARITO", AQUI / "busca.jsonl")).read_text().splitlines()]
    perguntas = [x for x in perguntas if x["parte"] == a.parte and x["edital"] in prontos]
    if a.amostra and a.amostra < len(perguntas):
        perguntas = random.Random(0).sample(perguntas, a.amostra)
    grupos = [x["edital"] for x in perguntas]
    print(
        f"{len(perguntas)} perguntas, {len(set(grupos))} editais, "
        f"mediana de {int(np.median([x['total_trechos'] for x in perguntas]))} trechos por edital"
    )

    saida = {}
    for m in a.metodos:
        with ThreadPoolExecutor(1 if "rerank" in m else 4) as ex:
            r = list(ex.map(lambda q, m=m: posicao(q, m, a.k), perguntas))
        pos = [x for x, _ in r]
        linha = {f"acerto@{k}": float(np.mean([bool(x and x <= k) for x in pos])) for k in (1, 3, 5, 10)}
        linha["mrr@10"] = float(np.mean([1 / x if x else 0 for x in pos]))
        linha["ic95_acerto@5"] = ic([float(bool(x and x <= 5)) for x in pos], grupos)
        linha["ms_mediana"] = float(np.median([ms for _, ms in r]))
        for eixo in ("estilo", "campo"):
            for v in sorted({x[eixo] for x in perguntas}):
                s = [bool(x and x <= 5) for x, q in zip(pos, perguntas, strict=True) if q[eixo] == v]
                linha[f"acerto@5/{v}"] = float(np.mean(s))
        saida[m] = linha
        lo, hi = linha["ic95_acerto@5"]
        print(
            f"{m:18s} @1 {linha['acerto@1']:.2f}  @3 {linha['acerto@3']:.2f}  @5 {linha['acerto@5']:.2f} "
            f"[{lo:.2f}-{hi:.2f}]  @10 {linha['acerto@10']:.2f}  mrr {linha['mrr@10']:.2f}  {linha['ms_mediana']:.0f} ms"
        )
        print("   @5 por grupo:", {k.split("/")[1]: round(v, 2) for k, v in linha.items() if "/" in k}, flush=True)
    if a.salvar:
        a.salvar.write_text(
            json.dumps(
                {"parte": a.parte, "perguntas": len(perguntas), "editais": len(set(grupos)), "metodos": saida},
                ensure_ascii=False,
                indent=1,
            )
        )


if __name__ == "__main__":
    main()
