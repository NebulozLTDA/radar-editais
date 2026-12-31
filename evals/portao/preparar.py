"""Gera editais.jsonl: o que a avaliação do Portão de Qualidade precisa dos editais de ajuste, e só isso.

uv run python evals/portao/preparar.py

Guarda o começo de cada edital e, do resto, o texto em volta do que uma regra pode responder: datas, valores,
números de processo e modo de disputa. CPF, RG, matrícula, e-mail e telefone saem mascarados, com o mesmo tamanho.
Para se a regra responder diferente no texto cortado. Precisa dos editais em data/.
"""

import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import extracao
from gabarito import parte

from radar_editais import config, formatos, paginas, regras

SAIDA = Path(__file__).parent / "editais.jsonl"
VOLTA = 250  # caracteres de cada lado. As regras olham no máximo 150
FORMA = re.compile(
    r"R\$|\d{1,2}\s*[/.-]\s*\d{1,2}\s*[/.-]\s*\d{2,4}|modo\s+de\s+disputa|processo\D{0,60}\d"
    rf"|\d\s*[ºo°]?\s+de\s+(?:{'|'.join(formatos.MESES)})",
    re.I,
)
PESSOAIS = [
    re.compile(p, re.I)
    for p in (
        r"\d{3}\.\d{3}\.\d{3}\s*-\s*\d{2}(?!\d)",
        r"(?<=cpf)[^\n\d]{0,20}\d[\d.\- ]{9,14}",
        r"(?:\brg\b|identidade|matr[íi]cula)[^\n\d]{0,20}\d[\d.\-/xX]{2,14}",
        r"[\w.+-]+\s?@\s?[\w.-]+",
        r"\(\s*0?\d{2}\s*\)\s*\d?[\s.]?\d{4}[\s.-]*\d{4}(?!\d)",
        r"(?<![\d.,/-])9?\d{4}-(?!20\d\d\b)\d{4}(?![\d/-])",
        r"(?:fone|tel\.?|telefones?|celular|whats\s?app|contato)\b[^\n\d]{0,15}\d[\d\s().\-/]{7,18}",
    )
]


def mascarar(texto: str) -> str:
    def cobrir(m: re.Match[str]) -> str:
        if "@" in m[0]:
            return re.sub(r"\w", "x", m[0])
        return re.sub(r"\d", "0", m[0])

    for padrao in PESSOAIS:
        texto = padrao.sub(cobrir, texto)
    return texto


def cortar(texto: str) -> str:
    partes: list[list[int]] = []
    for m in FORMA.finditer(texto):
        a, b = max(0, m.start() - VOLTA), min(len(texto), m.end() + VOLTA)
        if partes and a <= partes[-1][1]:
            partes[-1][1] = b
        else:
            partes.append([a, b])
    return "\n[…]\n".join(texto[a:b] for a, b in partes)


def reduzir(textos: list[str]) -> list[str]:
    saida, lidos = [], 0
    for t in textos:
        saida.append(mascarar(t if lidos < regras.INICIO else cortar(t)))
        lidos += len(t)
    return saida  # os trechos vazios ficam, para que "os 40 primeiros" sejam os mesmos do edital inteiro


def esperado(edital: str) -> dict[str, str | float | None]:
    """A resposta do PNCP para cada campo; None quando o edital não informa e o certo é não responder."""
    meta = json.loads((config.BRUTOS / edital / "meta.json").read_text())
    respostas = {
        "valor_total": meta["valorTotalEstimado"],
        "prazo_propostas": f"{datetime.fromisoformat(meta['dataEncerramentoProposta']):%d/%m/%Y}",
        "processo": (meta["processo"] or "").strip(),
        "modo_disputa": extracao.MODOS.get(meta["modoDisputaNome"], meta["modoDisputaNome"]),
        "registro_de_precos": "sim" if meta["srp"] else "não",
    }
    g = extracao.gabarito(edital)
    return {c: respostas[c] if g[c][1] else None for c in extracao.MEDIDOS if c in g}


def main() -> None:
    linhas = []
    for arq in sorted(config.PAGINAS.glob("*.json")):
        inteiros = [t.texto for t in paginas.trechos_de(arq.stem)]
        if parte(arq.stem) != "dev" or not any(inteiros):
            continue
        trechos, respostas = reduzir(inteiros), esperado(arq.stem)
        for campo in respostas:
            a, b = regras.extrair(inteiros, campo), regras.extrair(trechos, campo)
            if (a and a.valor) != (b and b.valor):
                sys.exit(f"{arq.stem}/{campo}: {a} no texto inteiro, {b} no cortado")
        linhas.append(json.dumps({"id": arq.stem, "esperado": respostas, "trechos": trechos}, ensure_ascii=False))
    SAIDA.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    print(len(linhas), "editais,", round(SAIDA.stat().st_size / 1e6, 1), "MB")


if __name__ == "__main__":
    main()
