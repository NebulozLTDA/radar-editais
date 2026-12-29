"""Linha de comando: radar-editais coletar | indexar | buscar | analisar."""

import argparse
import asyncio
import json
import logging
import time


def main() -> None:
    p = argparse.ArgumentParser(prog="radar-editais")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("coletar", help="baixa editais do PNCP")
    c.add_argument("--inicio", default="20261201")
    c.add_argument("--fim", default="20261210")
    c.add_argument("--alvo", type=int, default=200)
    c.add_argument("--simultaneos", type=int, default=10)
    i = sub.add_parser("indexar", help="extrai páginas e monta o índice no Postgres")
    i.add_argument("--so-texto", action="store_true", help="pula os embeddings")
    b = sub.add_parser("buscar", help="acha editais ou, com --edital, trechos dentro de um")
    b.add_argument("pergunta")
    b.add_argument("--edital")
    b.add_argument("--metodo", default="bm25+capa", help="só com --edital")
    b.add_argument("-k", type=int, default=5)
    n = sub.add_parser("analisar", help="extrai os campos e, com --ramo, recomenda participar ou não")
    n.add_argument("edital")
    n.add_argument("--llm", help="local, local-4b ou claude")
    n.add_argument("--ramo", help="o que a empresa faz")
    n.add_argument("--porte", default="demais", choices=("ME", "EPP", "demais"))
    n.add_argument("--campos", nargs="+")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    t = time.time()
    if a.cmd == "coletar":
        from .pncp import coletar

        print(json.dumps(asyncio.run(coletar(a.inicio, a.fim, a.alvo, simultaneos=a.simultaneos)), ensure_ascii=False))
    elif a.cmd == "indexar":
        from . import banco, paginas

        paginas.paginar()
        banco.criar_schema()
        print("editais novos:", banco.carregar_textos(), flush=True)
        if not a.so_texto:
            print("trechos com vetor:", banco.embutir_pendentes())
            banco.embutir_objetos()
            banco.indexar_vetores()
    elif a.cmd == "buscar":
        from .busca import buscar, buscar_editais

        if not a.edital:
            for e in buscar_editais(a.pergunta, a.k):
                print(f"[{e.nota:.3f}] {e.id} {e.uf} {e.objeto[:160]!r}")
            return
        for x in buscar(a.pergunta, a.edital, a.k, a.metodo):
            print(f"[{x.nota:.3f}] {x.edital_id} {x.tipo} p.{x.pagina}: {x.texto[:160]!r}")
    elif a.cmd == "analisar":
        from . import llm
        from .agentes import Perfil, analisar

        perfil = Perfil(a.ramo, a.porte) if a.ramo else None
        print(json.dumps(analisar(llm.criar(a.llm), a.edital, perfil, a.campos), ensure_ascii=False, indent=1))
    print(f"{time.time() - t:.1f}s")
