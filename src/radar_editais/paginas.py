"""PDF -> páginas de texto -> trechos. Um trecho nunca cruza páginas: a citação é exata."""

import json
import os
import re
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium

from . import config

MAX_PAGINAS = 400
ALVO = int(os.getenv("RADAR_TRECHO", "1000"))
SOBREPOSICAO = ALVO * 15 // 100


@dataclass(frozen=True)
class Trecho:
    doc: int
    tipo: str
    pagina: int
    ordem: int
    texto: str


def _limpar(texto: str) -> str:
    texto = texto.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    texto = re.sub(r"[ \t\u00a0]+", " ", texto)
    return re.sub(r"\n{3,}", "\n\n", texto).strip()


def remover_repetidas(paginas: list[str], fracao: float = 0.6) -> list[str]:
    """Tira cabeçalho e rodapé: linhas presentes na maioria das páginas (números normalizados).

    A primeira ocorrência fica: o número do processo muitas vezes só existe no cabeçalho.
    """
    if len(paginas) < 5:
        return paginas

    def chave(linha: str) -> str:
        return re.sub(r"\d+", "#", linha.strip().lower())

    contagem = Counter(k for p in paginas for k in {chave(x) for x in p.split("\n")} if k)
    repetidas = {k for k, n in contagem.items() if n >= fracao * len(paginas)}
    vistas: set[str] = set()
    saida = []
    for p in paginas:
        linhas = []
        for x in p.split("\n"):
            k = chave(x)
            if k in repetidas:
                if k in vistas:
                    continue
                vistas.add(k)
            linhas.append(x)
        saida.append("\n".join(linhas).strip())
    return saida


def ler_pdf(caminho: Path) -> list[str]:
    pdf = pdfium.PdfDocument(caminho)
    try:
        saida = []
        for i in range(min(len(pdf), MAX_PAGINAS)):
            pagina = pdf[i]
            tp = pagina.get_textpage()
            saida.append(_limpar(tp.get_text_bounded()))
            tp.close()
            pagina.close()
    finally:
        pdf.close()
    return remover_repetidas(saida)


def cortar(texto: str, alvo: int = ALVO, sobreposicao: int = SOBREPOSICAO) -> list[str]:
    """Corta em ~`alvo` caracteres, de preferência em quebra de linha, com sobreposição."""
    texto = texto.strip()
    if len(texto) <= alvo * 1.3:
        return [texto] if texto else []
    partes, inicio = [], 0
    while inicio < len(texto):
        fim = min(inicio + alvo, len(texto))
        if len(texto) - fim < alvo * 0.3:
            fim = len(texto)
        else:
            for sep in ("\n", ". ", " "):
                corte = texto.rfind(sep, inicio + alvo // 2, fim)
                if corte > 0:
                    fim = corte + len(sep)
                    break
        partes.append(texto[inicio:fim].strip())
        if fim >= len(texto):
            break
        proximo = texto.find(" ", max(inicio + 1, fim - sobreposicao))
        inicio = proximo + 1 if 0 < proximo < fim else fim
    return [p for p in partes if p]


def paginar_um(pasta: Path) -> tuple[str, int, int, str | None]:
    """Grava data/paginas/<id>.json. Devolve (id, páginas, caracteres, erro)."""
    destino = config.PAGINAS / f"{pasta.name}.json"
    meta = json.loads((pasta / "meta.json").read_text())
    docs, erro = [], None
    for n, d in enumerate(meta["documentos"]):
        try:
            docs.append({"doc": n, "tipo": d["tipo"], "titulo": d.get("titulo"), "publicado": d.get("publicado"),
                         "paginas": ler_pdf(pasta / d["arquivo"])})
        except pdfium.PdfiumError as e:
            erro = str(e)[:80]
    if docs:
        destino.write_text(json.dumps(docs, ensure_ascii=False))
    paginas = [p for d in docs for p in d["paginas"]]
    return pasta.name, len(paginas), sum(map(len, paginas)), erro


def paginar(processos: int = 4) -> list[tuple[str, int, int, str | None]]:
    config.PAGINAS.mkdir(parents=True, exist_ok=True)
    pastas = sorted(p.parent for p in config.BRUTOS.glob("*/meta.json"))
    pendentes = [p for p in pastas if not (config.PAGINAS / f"{p.name}.json").exists()]
    with ProcessPoolExecutor(processos) as ex:
        return list(ex.map(paginar_um, pendentes, chunksize=2))


def vigentes(docs: list[dict]) -> list[dict]:
    """Descarta versões substituídas do edital.

    O órgão republica o edital no mesmo registro e deixa o antigo lá, com o prazo velho. Mas nem
    todo arquivo "Edital" é uma versão: há capas, certidões e anexos. São versões do mesmo texto
    os arquivos que têm mais da metade das linhas em comum. Entre elas vale a que se declara
    republicada ou retificada no título; sem isso, a mais recente.
    """
    def linhas(d: dict) -> set[str]:
        return {" ".join(x.split()).lower() for p in d["paginas"] for x in p.splitlines() if len(x) > 20}

    def ordem(d: dict) -> tuple:
        return bool(re.search(r"republ|\brepub|retific|rerrat", d.get("titulo") or "", re.I)), d.get("publicado") or ""

    ficam: list[tuple[dict, set[str]]] = []
    for d in sorted((d for d in docs if d["tipo"] == "Edital"), key=ordem, reverse=True):
        meu = linhas(d)
        if not any(len(meu & outro) > 0.5 * len(meu | outro) for _, outro in ficam if meu | outro):
            ficam.append((d, meu))
    ids = {d["doc"] for d, _ in ficam}
    return [d for d in docs if d["tipo"] != "Edital" or d["doc"] in ids]


def trechos_de(edital_id: str) -> list[Trecho]:
    docs = vigentes(json.loads((config.PAGINAS / f"{edital_id}.json").read_text()))
    return [
        Trecho(d["doc"], d["tipo"], n + 1, i, parte)
        for d in docs
        for n, pagina in enumerate(d["paginas"])
        for i, parte in enumerate(cortar(pagina))
    ]
