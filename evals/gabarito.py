"""Gera as perguntas de avaliação da busca sem anotação manual.

O PNCP publica os mesmos fatos duas vezes: em campos estruturados e dentro do PDF. O campo
dá a resposta certa; os trechos do PDF que a contêm são os trechos relevantes. Cada fato é
perguntado de dois jeitos: `formal` (vocabulário do edital) e `coloquial` (como um fornecedor
falaria). Fatos que não aparecem no PDF ficam de fora daqui e viram casos de abstenção na
avaliação de extração.

    uv run python evals/gabarito.py
"""

import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path

from radar_editais import config, formatos, paginas

SAIDA = Path(os.getenv("RADAR_GABARITO", Path(__file__).parent / "busca.jsonl"))

PERGUNTAS = {
    "valor": ("Qual é o valor total estimado da contratação?", "Quanto o órgão pretende gastar no máximo com essa compra?"),
    "prazo": (
        "Qual a data e o horário limite para recebimento das propostas e abertura da sessão pública?",
        "Até quando eu posso mandar minha proposta?",
    ),
    "processo": (
        "Qual é o número do processo administrativo?",
        "Que número eu uso para acompanhar o processo dentro do órgão?",
    ),
    "item": ("Qual é o valor unitário estimado do item {d}?", "Quanto pagam por cada {d}?"),
}


def parte(edital_id: str) -> str:
    """Divisão fixa por edital: ajustes só olham `dev`; o número publicado é o de `teste`."""
    return "dev" if hashlib.sha256(edital_id.encode()).digest()[0] < 77 else "teste"


def fatos(meta: dict, itens: list[dict]):
    """Produz (campo, descrição, função que diz se um trecho contém a resposta)."""
    sigiloso = any(i["orcamentoSigiloso"] for i in itens)
    if (v := meta["valorTotalEstimado"] or 0) > 0 and not sigiloso:
        yield "valor", "", lambda t: formatos.contem_valor(t, v)
    if meta["dataEncerramentoProposta"]:
        d = datetime.fromisoformat(meta["dataEncerramentoProposta"])
        yield "prazo", "", formatos.padrao_data(d).search
    processo = (meta["processo"] or "").strip()
    if len(re.sub(r"\D", "", processo)) >= 5:  # números curtos casariam por acaso
        yield "processo", "", re.compile(rf"(?<!\d){re.escape(processo)}(?!\d)").search
    com_preco = [i for i in itens if (i["valorUnitarioEstimado"] or 0) > 0 and not i["orcamentoSigiloso"]]
    if com_preco:
        i = com_preco[len(com_preco) // 2]
        descricao = " ".join(i["descricao"].split()[:12])
        chaves = formatos.palavras(descricao)[:6]
        preco = formatos.padrao_valor(i["valorUnitarioEstimado"])

        def contem(t: str) -> bool:
            baixo = t.lower()
            return bool(preco.search(t)) and sum(c in baixo for c in chaves) >= max(1, 0.6 * len(chaves))

        if chaves:
            yield "item", descricao, contem


def main() -> None:
    linhas, contagem = [], {}
    for arq in sorted(config.PAGINAS.glob("*.json")):
        pasta = config.BRUTOS / arq.stem
        trechos = paginas.trechos_de(arq.stem)
        meta, itens = (json.loads((pasta / f).read_text()) for f in ("meta.json", "itens.json"))
        for campo, descricao, contem in fatos(meta, itens):
            relevantes = [[t.doc, t.pagina, t.ordem] for t in trechos if contem(t.texto)]
            if not relevantes:
                continue
            for estilo, modelo in zip(("formal", "coloquial"), PERGUNTAS[campo], strict=True):
                linhas.append(
                    {
                        "edital": arq.stem,
                        "parte": parte(arq.stem),
                        "campo": campo,
                        "estilo": estilo,
                        "pergunta": modelo.format(d=descricao),
                        "relevantes": relevantes,
                        "total_trechos": len(trechos),
                    }
                )
                contagem[(parte(arq.stem), campo)] = contagem.get((parte(arq.stem), campo), 0) + 1
    SAIDA.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in linhas))
    print(len(linhas), "perguntas", {f"{a}/{b}": n for (a, b), n in sorted(contagem.items())})


if __name__ == "__main__":
    main()
