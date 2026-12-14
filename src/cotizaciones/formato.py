"""Number formatting. Money never goes through float."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal


def plano(d: Decimal) -> str:
    """Machine form without exponent or trailing zeros: Decimal('170000.00') -> '170000'."""
    return format(d.normalize(), "f")


def es(d: Decimal, decimales: int | None = None) -> str:
    """Spanish (es-AR) display form: 185000 -> '185.000', 1.1 -> '1,10' with decimales=2."""
    if decimales is None:
        decimales = 0 if d == d.to_integral_value() else 2
    cuantizado = d.quantize(Decimal(1).scaleb(-decimales), rounding=ROUND_HALF_UP)
    texto = f"{cuantizado:,.{decimales}f}"
    return texto.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def es_tasa(d: Decimal) -> str:
    """An exchange rate with all its significant decimals (at least two): 1.1 -> '1,10',
    1.0875 -> '1,0875'. Rounding the rate on display would make the shown arithmetic wrong."""
    return es(d, max(2, -d.normalize().as_tuple().exponent))


def y(nombres: list[str]) -> str:
    """'A', 'A y B', 'A, B y C'."""
    return nombres[0] if len(nombres) == 1 else ", ".join(nombres[:-1]) + " y " + nombres[-1]


def plural(n: int, singular: str, plural_: str | None = None) -> str:
    return f"{n} {singular if n == 1 else (plural_ or singular + 's')}"


def redondear_dinero(d: Decimal) -> Decimal:
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


_MARKDOWN_ESPECIALES = re.compile(r"([\\`*_\[\]<>|])")
# GitHub-flavored Markdown turns bare "https://..." and "www...." into links. Escaping the
# colon or the dot keeps them as plain text (checked against GitHub's renderer).
_ESQUEMA = re.compile(r"(?i)\b(https?|ftp):(?=//)")
_WWW = re.compile(r"(?i)\b(www)\.(?=\w)")


def codigo(texto: str) -> str:
    """Inline code that the text cannot break out of: the fence is one backtick longer than
    any run inside it, and line breaks become spaces. Markdown renders no links or HTML
    inside a code span, so a hostile file name stays inert."""
    texto = re.sub(r"[\r\n]+", " ", texto)
    cerco = "`" * (max((len(t) for t in re.findall(r"`+", texto)), default=0) + 1)
    relleno = " " if texto[:1] == "`" or texto[-1:] == "`" else ""
    return f"{cerco}{relleno}{texto}{relleno}{cerco}"


def md(texto: str) -> str:
    """Escape document text before it goes into Markdown, so a supplier's file cannot inject
    links, HTML or table cells into the report or the drafts. (An e-mail address may still
    be shown as a mailto link by some viewers.)"""
    t = _MARKDOWN_ESPECIALES.sub(r"\\\1", " ".join(texto.split()))
    return _WWW.sub(r"\1\\.", _ESQUEMA.sub(r"\1\\:", t))
