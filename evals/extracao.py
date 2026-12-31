"""Mede a extração contra os campos estruturados do PNCP, que o modelo nunca vê.

    uv run python evals/extracao.py --modelo regra --parte teste
    uv run python evals/extracao.py --modelo local --parte teste --editais 25

Cada resposta cai em um de cinco casos:
  certa      respondeu e bate com o PNCP
  errada     respondeu e não bate
  omissa     não respondeu, mas a resposta está no texto
  abstencao  não respondeu, e o edital de fato não informa (é o certo a fazer)
  inventada  respondeu, mas o edital não informa

O PNCP e o PDF às vezes discordam: o órgão adia o prazo sem trocar o arquivo, por exemplo.
Quando o valor do PNCP não está no texto e não há prova de que o edital omite o dado, o caso
sai da conta, porque não há como saber quem está certo.

exclusivo_me_epp fica fora: o PNCP marca "Sem benefício" em itens que o edital reserva a ME/EPP.

precisão = certas / respondidas; cobertura = certas / dados que o edital informa.
"""

import argparse
import json
import random
import re
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from gabarito import parte

from radar_editais import config, formatos, llm, paginas
from radar_editais.agentes import CAMPOS, Fato, extrair_por_llm, extrair_por_regra

MEDIDOS = ("valor_total", "prazo_propostas", "processo", "modo_disputa", "registro_de_precos")
MODOS = {"Aberto": "aberto", "Aberto-Fechado": "aberto e fechado", "Fechado-Aberto": "fechado e aberto"}


def _numero(t: str) -> str:
    return re.sub(r"^0+", "", re.sub(r"\W", "", t.lower()))


def gabarito(edital: str) -> dict:
    """Devolve {campo: (confere(valor) -> bool, o edital informa?)}."""
    meta = json.loads((config.BRUTOS / edital / "meta.json").read_text())
    itens = json.loads((config.BRUTOS / edital / "itens.json").read_text())
    texto = "\n".join(t.texto for t in paginas.trechos_de(edital))
    g: dict = {}

    v = meta["valorTotalEstimado"] or 0
    if any(i["orcamentoSigiloso"] for i in itens):
        g["valor_total"] = (lambda x: False, False)
    elif v > 0 and formatos.contem_valor(texto, v):
        g["valor_total"] = (lambda x: (n := formatos.ler_reais(x)) is not None and formatos.proximo(n, v), True)

    d = datetime.fromisoformat(meta["dataEncerramentoProposta"])
    if formatos.padrao_data(d).search(texto):
        g["prazo_propostas"] = (lambda x: (y := formatos.ler_data(x)) is not None and y.date() == d.date(), True)
    elif not any(d.year - 1 <= x.year <= d.year + 1 for x in formatos.datas(texto)):
        g["prazo_propostas"] = (lambda x: False, False)  # nenhuma data recente: modelo em branco

    p = (meta["processo"] or "").strip()
    if len(re.sub(r"\D", "", p)) >= 5 and p in texto:
        g["processo"] = (lambda x: _numero(x) == _numero(p), True)

    # Opções não têm forma única no texto; considera-se que todo edital as informa.
    g["modo_disputa"] = (lambda x: x.lower() == MODOS.get(meta["modoDisputaNome"]), True)
    g["registro_de_precos"] = (lambda x: x.lower() == ("sim" if meta["srp"] else "não"), True)
    return g


def classificar(f: Fato, confere, informa: bool) -> str:
    if f.valor is not None:
        return "certa" if confere(f.valor) else "errada" if informa else "inventada"
    return "omissa" if informa else "abstencao"


def resumo(casos: list[str]) -> dict:
    c = Counter(casos)
    respondidas = c["certa"] + c["errada"] + c["inventada"]
    informa = c["certa"] + c["errada"] + c["omissa"]
    fora = c["abstencao"] + c["inventada"]
    return {
        "n": len(casos),
        **{k: c[k] for k in ("certa", "errada", "omissa", "abstencao", "inventada")},
        "precisao": round(c["certa"] / respondidas, 3) if respondidas else None,
        "cobertura": round(c["certa"] / informa, 3) if informa else None,
        "abstencao_correta": round(c["abstencao"] / fora, 3) if fora else None,
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--modelo", default="regra", help="regra, local, local-4b ou claude")
    p.add_argument("--parte", choices=("dev", "teste"), default="dev")
    p.add_argument("--editais", type=int, help="sorteia N editais")
    p.add_argument("--campos", nargs="+", default=MEDIDOS, choices=MEDIDOS)
    p.add_argument("--minutos", type=float, default=60, help="para de começar editais novos depois disso")
    p.add_argument("--salvar", type=Path)
    p.add_argument("--detalhes", type=Path, help="jsonl com cada resposta; retoma de onde parou")
    a = p.parse_args()

    editais = sorted(x.stem for x in config.PAGINAS.glob("*.json") if parte(x.stem) == a.parte)
    editais = [e for e in editais if any(t.texto for t in paginas.trechos_de(e))]
    random.Random(0).shuffle(editais)
    editais = editais[: a.editais]
    modelo = None if a.modelo == "regra" else llm.criar(a.modelo)

    linhas = []
    if a.detalhes and a.detalhes.exists():
        linhas = [json.loads(x) for x in a.detalhes.read_text().splitlines()]
    feitos = {(x["edital"], x["campo"]) for x in linhas}
    inicio = time.time()
    for e in editais:
        if time.time() - inicio > a.minutos * 60:
            print("tempo esgotado; resultado parcial")
            break
        g = gabarito(e)
        for nome in a.campos:
            if nome not in g or (e, nome) in feitos:
                continue
            t = time.time()
            fato, usos = (extrair_por_regra(e, nome), []) if modelo is None else extrair_por_llm(modelo, e, nome)
            linhas.append(
                {
                    "edital": e,
                    "campo": nome,
                    "caso": classificar(fato, *g[nome]),
                    "valor": fato.valor,
                    "situacao": fato.situacao,
                    "motivo": fato.motivo,
                    "pagina": fato.pagina,
                    "citacao": fato.citacao,
                    "tentativas": fato.tentativas,
                    "s": round(time.time() - t, 1),
                    "entrada": sum(u.entrada for u in usos),
                    "saida": sum(u.saida for u in usos),
                }
            )
            if a.detalhes:
                with a.detalhes.open("a") as f:
                    f.write(json.dumps(linhas[-1], ensure_ascii=False) + "\n")

    por = defaultdict(list)
    for x in linhas:
        por[x["campo"]].append(x["caso"])
        por["TODOS"].append(x["caso"])
    r = {k: resumo(v) for k, v in por.items()}
    print(
        f"{a.modelo} | {a.parte} | {len({x['edital'] for x in linhas})} editais | "
        f"mediana {sorted(x['s'] for x in linhas)[len(linhas) // 2]} s por campo"
    )
    for k in (*a.campos, "TODOS"):
        if k in r:
            print(f"  {k:20s} {r[k]}")
    if a.salvar:
        a.salvar.write_text(json.dumps({"modelo": a.modelo, "parte": a.parte, "campos": r}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    assert set(MEDIDOS) <= set(CAMPOS)
    main()
