"""Coleta itens de pregões eletrônicos com preço estimado e preço vencedor, na API pública do PNCP.

    uv run python evals/preco/coletar.py treino_04 20260401 20260430 310   # idem para maio, junho e julho
    uv run python evals/preco/coletar.py ajuste 20260801 20260831 350
    uv run python evals/preco/coletar.py teste 20260901 20260930 600

Sorteia páginas da consulta com semente fixa e, de cada pregão com resultado, até 5 itens. Retoma de onde parou.
Não guarda nome nem documento do fornecedor.
"""

import json
import random
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SAIDA = Path(__file__).parents[2] / "data" / "precos"
CONSULTA = (
    "https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao?codigoModalidadeContratacao=6&tamanhoPagina=50"
    "&dataInicial={}&dataFinal={}&pagina={}"
)
COMPRA = "https://pncp.gov.br/api/pncp/v1/orgaos/{}/compras/{}/{}"
POR_PAGINA, POR_PREGAO, SEMENTE = 12, 5, 2029
DO_ITEM = (
    "numeroItem", "descricao", "quantidade", "unidadeMedida", "valorUnitarioEstimado", "materialOuServico",
    "tipoBeneficio", "itemCategoriaId", "ncmNbsCodigo",
)  # fmt: skip


def pegar(url: str):
    for n in range(5):
        try:
            pedido = urllib.request.Request(url, headers={"User-Agent": "radar-editais"})
            with urllib.request.urlopen(pedido, timeout=30) as r:
                return json.load(r) if r.status == 200 else None
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:
                return None
        except (OSError, ValueError):
            pass
        time.sleep(1.5 * 2**n)
    return None


def serve(item: dict) -> bool:
    """Item com os dois preços e disputado por menor preço. Orçamento sigiloso e maior desconto ficam fora."""
    return bool(
        item.get("temResultado")
        and not item.get("orcamentoSigiloso")
        and item.get("criterioJulgamentoId") == 1
        and (item.get("valorUnitarioEstimado") or 0) > 0
        and (item.get("quantidade") or 0) > 0
    )


def pregao(c: dict) -> dict:
    base = COMPRA.format(c["orgaoEntidade"]["cnpj"], c["anoCompra"], c["sequencialCompra"])
    itens = pegar(f"{base}/itens?pagina=1&tamanhoPagina=100") or []
    bons = [i for i in itens if serve(i)]
    sorteio = random.Random(c["numeroControlePNCP"])
    guardados = []
    for i in sorteio.sample(bons, min(POR_PREGAO, len(bons))):
        r = [x for x in pegar(f"{base}/itens/{i['numeroItem']}/resultados") or [] if not x.get("dataCancelamento")]
        r = min(r, key=lambda x: x.get("ordemClassificacaoSrp") or 1, default=None)
        if r and (r.get("valorUnitarioHomologado") or 0) > 0:
            guardados.append(
                {k: i.get(k) for k in DO_ITEM}
                | {"vencedor": r["valorUnitarioHomologado"], "resultado_em": r.get("dataResultado")}
            )
    unidade = c.get("unidadeOrgao") or {}
    return {
        "id": c["numeroControlePNCP"],
        "publicado": c["dataPublicacaoPncp"][:10],
        "uf": unidade.get("ufSigla"),
        "orgao": c["orgaoEntidade"]["cnpj"],
        "esfera": c["orgaoEntidade"].get("esferaId"),
        "srp": c.get("srp"),
        "modo": c.get("modoDisputaId"),
        "total_estimado": c.get("valorTotalEstimado"),
        "objeto": c.get("objetoCompra"),
        "n_itens": len(itens),
        "n_com_resultado": sum(bool(i.get("temResultado")) for i in itens),
        "itens": guardados,
    }


def main() -> None:
    nome, ini, fim, alvo = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
    SAIDA.mkdir(parents=True, exist_ok=True)
    arquivo = SAIDA / f"{nome}.jsonl"
    feitos = {json.loads(x)["id"]: bool(json.loads(x)["itens"]) for x in arquivo.open()} if arquivo.exists() else {}
    paginas = list(range(1, pegar(CONSULTA.format(ini, fim, 1))["totalPaginas"] + 1))
    random.Random(SEMENTE).shuffle(paginas)
    uteis, vistos = sum(feitos.values()), 0
    with arquivo.open("a") as f, ThreadPoolExecutor(6) as fila:
        for p in paginas:
            if uteis >= alvo:
                break
            lote = (pegar(CONSULTA.format(ini, fim, p)) or {}).get("data", [])
            lote = random.Random(SEMENTE + p).sample(lote, min(POR_PAGINA, len(lote)))
            vistos += len(lote)
            # Sem valor homologado, o pregão ainda não tem resultado: nem vale pedir os itens
            novos = [c for c in lote if c["numeroControlePNCP"] not in feitos and c.get("valorTotalHomologado")]
            for d in fila.map(pregao, novos):
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
                feitos[d["id"]] = bool(d["itens"])
                uteis += feitos[d["id"]]
            f.flush()
            print(f"{nome}: página {p}, {vistos} vistos, {uteis} com preço", flush=True)


if __name__ == "__main__":
    main()
