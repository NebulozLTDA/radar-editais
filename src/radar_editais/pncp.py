"""Coleta de pregões eletrônicos na API pública do PNCP.

Cada edital vira uma pasta com `meta.json` (campos estruturados, usados como gabarito
nas avaliações), `itens.json` e os PDFs originais.
"""

import asyncio
import hashlib
import io
import json
import logging
import random
import time
import zipfile
from pathlib import Path

import httpx

from . import config

log = logging.getLogger(__name__)

CONSULTA = "https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao"
COMPRAS = "https://pncp.gov.br/api/pncp/v1/orgaos/{cnpj}/compras/{ano}/{seq}"
PREGAO_ELETRONICO = 6
TIPOS_DE_DOCUMENTO = ("Edital", "Termo de Referência")
MAX_DOCUMENTOS = 4
MAX_BYTES = 15_000_000


def slug(numero_controle: str) -> str:
    return numero_controle.replace("/", "-")


async def _get(cliente: httpx.AsyncClient, url: str, tentativas: int = 4, **kw) -> httpx.Response:
    for n in range(tentativas):
        try:
            r = await cliente.get(url, **kw)
            if r.status_code == 429 or r.status_code >= 500:
                raise httpx.HTTPStatusError(str(r.status_code), request=r.request, response=r)
            r.raise_for_status()
            return r
        except (httpx.TransportError, httpx.HTTPStatusError) as e:
            definitivo = isinstance(e, httpx.HTTPStatusError) and (
                e.response.status_code < 500 and e.response.status_code != 429
            )
            if definitivo or n == tentativas - 1:
                raise
            await asyncio.sleep(1.5 * 2**n + random.random())
    raise AssertionError("inalcançável")


def extrair_pdfs(conteudo: bytes) -> list[bytes]:
    """Devolve os PDFs de um arquivo do PNCP, que pode ser PDF ou ZIP com PDFs dentro."""
    if conteudo[:4] == b"%PDF":
        return [conteudo]
    if conteudo[:2] != b"PK":
        return []
    try:
        with zipfile.ZipFile(io.BytesIO(conteudo)) as z:
            membros = [
                i for i in z.infolist()
                if i.filename.lower().endswith(".pdf") and i.file_size <= MAX_BYTES
            ]
            membros.sort(key=lambda i: ("edital" not in i.filename.lower(), i.filename))
            return [b for b in (z.read(i) for i in membros[:MAX_DOCUMENTOS]) if b[:4] == b"%PDF"]
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
        return []


async def _baixar(cliente: httpx.AsyncClient, compra: dict, destino: Path) -> str:
    base = COMPRAS.format(
        cnpj=compra["orgaoEntidade"]["cnpj"], ano=compra["anoCompra"], seq=compra["sequencialCompra"]
    )
    arquivos = (await _get(cliente, f"{base}/arquivos")).json()
    arquivos = [a for a in arquivos if a.get("tipoDocumentoNome") in TIPOS_DE_DOCUMENTO]
    if not any(a["tipoDocumentoNome"] == "Edital" for a in arquivos):
        return "sem edital"
    # Editais antes dos anexos e o mais novo primeiro: o limite de arquivos não pode cortar a retificação.
    arquivos.sort(key=lambda a: a.get("dataPublicacaoPncp") or "", reverse=True)
    arquivos.sort(key=lambda a: a["tipoDocumentoNome"] != "Edital")
    itens = (await _get(cliente, f"{base}/itens", params={"pagina": 1, "tamanhoPagina": 50})).json()

    vistos: set[str] = set()
    documentos: list[tuple[dict, bytes]] = []
    for a in arquivos[:MAX_DOCUMENTOS]:
        corpo = (await _get(cliente, a["url"])).content
        if len(corpo) > MAX_BYTES:
            continue
        for pdf in extrair_pdfs(corpo):
            h = hashlib.sha256(pdf).hexdigest()
            if h not in vistos:
                vistos.add(h)
                documentos.append((a, pdf))
    if not documentos:
        return "sem pdf"

    destino.mkdir(parents=True, exist_ok=True)
    registro = []
    for n, (a, pdf) in enumerate(documentos[:MAX_DOCUMENTOS]):
        nome = f"{n}.pdf"
        (destino / nome).write_bytes(pdf)
        registro.append({
            "arquivo": nome, "tipo": a["tipoDocumentoNome"], "titulo": a.get("titulo"),
            "publicado": a.get("dataPublicacaoPncp"), "sha256": hashlib.sha256(pdf).hexdigest()})
    (destino / "itens.json").write_text(json.dumps(itens, ensure_ascii=False))
    # meta.json por último: sua presença marca o edital como completo.
    (destino / "meta.json").write_text(
        json.dumps({**compra, "documentos": registro}, ensure_ascii=False)
    )
    return "ok"


async def coletar(inicio: str, fim: str, alvo: int, semente: int = 7, simultaneos: int = 8) -> dict:
    """Sorteia páginas da consulta e baixa editais até atingir `alvo`. É retomável."""
    sorteio = random.Random(semente)
    config.BRUTOS.mkdir(parents=True, exist_ok=True)
    contagem: dict[str, int] = {}
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(40, connect=15), follow_redirects=True,
        headers={"User-Agent": "radar-editais/0.1"},
        limits=httpx.Limits(max_connections=simultaneos),
    ) as cliente:
        params = {
            "dataInicial": inicio, "dataFinal": fim, "tamanhoPagina": 50,
            "codigoModalidadeContratacao": PREGAO_ELETRONICO,
        }
        total = (await _get(cliente, CONSULTA, params={**params, "pagina": 1})).json()["totalPaginas"]
        paginas = sorteio.sample(range(1, total + 1), k=min(total, max(4, alvo // 8)))

        async def pagina(p: int) -> list[dict]:
            linhas = (await _get(cliente, CONSULTA, params={**params, "pagina": p})).json()["data"]
            return linhas

        respostas = await asyncio.gather(*(pagina(p) for p in paginas), return_exceptions=True)
        candidatos = {}
        for r in respostas:
            if isinstance(r, list):
                for c in sorteio.sample(r, k=min(12, len(r))):
                    candidatos[c["numeroControlePNCP"]] = c
        fila = list(candidatos.values())
        sorteio.shuffle(fila)

        trava = asyncio.Semaphore(simultaneos)
        em_andamento = 0

        async def um(c: dict) -> None:
            nonlocal em_andamento
            async with trava:
                while contagem.get("ok", 0) + em_andamento >= alvo:
                    if contagem.get("ok", 0) >= alvo:
                        return
                    await asyncio.sleep(0.2)
                em_andamento += 1
                comeco = time.monotonic()
                destino = config.BRUTOS / slug(c["numeroControlePNCP"])
                if (destino / "meta.json").exists():
                    situacao = "ok"
                else:
                    try:
                        situacao = await asyncio.wait_for(_baixar(cliente, c, destino), 60)
                    except (httpx.HTTPError, TimeoutError, ValueError, KeyError) as e:
                        situacao = f"erro: {type(e).__name__}"
                em_andamento -= 1
                contagem[situacao] = contagem.get(situacao, 0) + 1
                log.info("%s %s %.1fs", c["numeroControlePNCP"], situacao, time.monotonic() - comeco)

        log.info("%d candidatos de %d paginas", len(fila), len(paginas))
        await asyncio.gather(*(um(c) for c in fila))
    return contagem
