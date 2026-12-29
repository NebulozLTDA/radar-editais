"""Valores e datas em português: escrever, reconhecer no texto e comparar."""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
         "setembro", "outubro", "novembro", "dezembro")


def reais(v: float | Decimal) -> str:
    """1234.5 -> '1.234,50'"""
    return f"{Decimal(str(v)):,.2f}".translate(str.maketrans(",.", ".,"))


def ler_reais(texto: str) -> Decimal | None:
    """Lê '1.234,50', 'R$ 1234,5', '1234.50' ou '1.234'. Devolve None se não houver número."""
    m = re.search(r"\d[\d.,]*", texto or "")
    if not m:
        return None
    n = m.group().rstrip(".,")
    if "," in n:
        n = n.replace(".", "").replace(",", ".")
    elif n.count(".") > 1 or re.fullmatch(r"\d{1,3}\.\d{3}", n):
        n = n.replace(".", "")
    try:
        return Decimal(n)
    except InvalidOperation:
        return None


def padrao_valor(v: float | Decimal) -> re.Pattern[str]:
    """Casa o valor escrito com ou sem ponto de milhar, e só ele (não um pedaço de outro)."""
    com = reais(v)
    sem = com.replace(".", "")
    return re.compile(rf"(?<![\d.,])(?:{re.escape(com)}|{re.escape(sem)})(?!\d)")


def proximo(a: Decimal, b: float | Decimal, tolerancia: float = 0.005) -> bool:
    """O total do PNCP é a soma de itens arredondados e costuma diferir um pouco do edital."""
    return abs(float(a) - float(b)) <= tolerancia * float(b)


def contem_valor(texto: str, v: float | Decimal) -> bool:
    """O texto traz algum valor em reais (com centavos) próximo de `v`?"""
    achados = re.findall(r"(?<![\d.,])\d[\d.]*,\d{2}(?!\d)", texto)
    return any((n := ler_reais(x)) is not None and proximo(n, v) for x in achados)


def padrao_data(d: datetime) -> re.Pattern[str]:
    ano = rf"(?:{d.year // 100:02d})?{d.year % 100:02d}"
    mes = rf"0?{d.month}"
    extenso = rf"{MESES[d.month - 1]}\s+de\s+{d.year // 1000}\.?{d.year % 1000:03d}"
    return re.compile(
        rf"(?<!\d)0?{d.day}(?:\s*[/.-]\s*{mes}\s*[/.-]\s*{ano}(?!\d)|\s*[ºo°]?\s+de\s+{extenso})", re.I)


# Ano com ponto só vale por extenso: entre números, "2.026" é código orçamentário ("10.12.2.026").
_DATA = re.compile(
    r"(?<!\d)(\d{1,2})\s*[/.-]\s*(\d{1,2})\s*[/.-]\s*(\d{4}|\d{2})(?!\d)"
    rf"|(?<!\d)(\d{{1,2}})\s*[ºo°]?\s+de\s+({'|'.join(MESES)})\s+de\s+(\d\.?\d{{3}})", re.I)
_HORA = r"(?<![\d/.,-])([01]?\d|2[0-3])\s*(?:h(?:oras)?|:)\s*([0-5]\d)?"
_HORA_DEPOIS = re.compile(_HORA, re.I)
_HORA_ANTES = re.compile(_HORA + r"\s*(?:m(?:in)?\.?|h(?:oras)?)?\s*(?:/|-|,|do\s+dia|de|em)?\s*$", re.I)


def datas_com_fim(texto: str) -> list[tuple[datetime, int]]:
    """As datas completas do texto, na ordem, com a hora que as acompanha e a posição em que cada data termina.

    Meia-noite representa "sem hora". Um prazo escrito como 00:00 fica igual a um sem hora.
    """
    texto = texto or ""
    achadas, saida = list(_DATA.finditer(texto)), []
    for i, m in enumerate(achadas):
        fim = achadas[i + 1].start() if i + 1 < len(achadas) else len(texto)
        depois = texto[m.end(): min(fim, m.end() + 60)]
        antes = texto[achadas[i - 1].end() if i else 0: m.start()][-30:]
        h = _HORA_DEPOIS.search(depois.split("\n")[0]) or _HORA_ANTES.search(antes) or _HORA_DEPOIS.search(depois)
        dia, mes, ano = (m[1], m[2], m[3]) if m[1] else (m[4], MESES.index(m[5].lower()) + 1, m[6])
        ano = int(ano.replace(".", ""))
        if ano < 100:
            ano += 1900 if ano >= 69 else 2000  # o mesmo corte do %y de strptime
        try:
            d = datetime(ano, int(mes), int(dia), int(h[1]) if h else 0, int(h[2] or 0) if h else 0)
        except ValueError:
            continue
        saida.append((d, m.end()))
    return saida


def datas(texto: str) -> list[datetime]:
    return [d for d, _ in datas_com_fim(texto)]


def ler_data(texto: str) -> datetime | None:
    """A primeira data completa do texto."""
    return next(iter(datas(texto)), None)


def tem_hora(d: datetime) -> bool:
    return (d.hour, d.minute) != (0, 0)


def escrever_data(d: datetime) -> str:
    return f"{d:%d/%m/%Y %H:%M}" if tem_hora(d) else f"{d:%d/%m/%Y}"


def palavras(texto: str) -> list[str]:
    return re.findall(r"\w{4,}", texto.lower())


# Que forma a resposta tem no texto. Serve para descartar trechos que não podem respondê-la.
TEM_VALOR = re.compile(r"(?<![\d.,])\d[\d.]*,\d{2}(?!\d)")
TEM_DATA = re.compile(
    r"\d{1,2}\s*[/.-]\s*\d{1,2}\s*[/.-]\s*(?:20)?\d{2}(?!\d)"
    rf"|\d\s*[ºo°]?\s+de\s+(?:{'|'.join(MESES)})", re.I)
TEM_CODIGO = re.compile(r"\d[\d.\-/]{3,}\d|\d+/\d{2,4}")
