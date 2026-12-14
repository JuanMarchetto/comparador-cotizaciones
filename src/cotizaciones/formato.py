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


def redondear_dinero(d: Decimal) -> Decimal:
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


_MARKDOWN_ESPECIALES = re.compile(r"([\\`*_\[\]<>|])")


def md(texto: str) -> str:
    """Escape document text before it goes into Markdown, so a supplier's file cannot inject
    links, HTML or table cells into the report or the drafts."""
    return _MARKDOWN_ESPECIALES.sub(r"\\\1", " ".join(texto.split()))
