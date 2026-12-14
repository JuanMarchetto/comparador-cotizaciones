"""Deterministic parsers for numbers, power, money and durations.

Each parser reads a fragment of text and returns values together with the character span
they came from. Both extractors use these parsers: the rule-based extractor runs them on
every line, and the LLM extractor runs them on the span the model cites. A number therefore
always comes out of the document text, never out of the model's answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from .formato import plano
from .modelos import Dinero, Duracion, Potencia, Texto, Valor

# A number with optional thousands grouping and an optional decimal part, in either
# Spanish (1.200,50) or English (1,200.50) style. The lookarounds stop a match from
# starting or ending in the middle of a longer number.
NUM = r"(?<![\d.,])(?:\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)(?!\d)"


@dataclass
class Hallazgo:
    valor: Valor | None
    inicio: int  # 0-based offset in the fragment
    fin: int  # exclusive
    notas: list[str] = field(default_factory=list)


def parse_numero(texto: str) -> tuple[Decimal, list[str]]:
    """Parse '1.200', '1,250', '185.000,00' or '170,000.50' into a Decimal.

    A single separator followed by exactly three digits is read as a thousands separator.
    That reading is ambiguous ('1.200' is 1.2 in English notation), so it comes back with a
    note that ends up in the decision log.
    """
    t = texto.strip()
    if "." in t and "," in t:
        decimal_sep = "." if t.rfind(".") > t.rfind(",") else ","
        grupo_sep = "," if decimal_sep == "." else "."
        entero, fraccion = t.rsplit(decimal_sep, 1)
        return Decimal(entero.replace(grupo_sep, "") + "." + fraccion), []
    for sep in ".,":
        if sep not in t:
            continue
        partes = t.split(sep)
        if len(partes) > 2:  # 1.200.000
            return Decimal("".join(partes)), []
        if len(partes[1]) == 3:
            valor = Decimal("".join(partes))
            nombre = "punto" if sep == "." else "coma"
            return valor, [f"«{t}» se leyó como {plano(valor)} ({nombre} como separador de miles, no decimal)"]
        return Decimal(partes[0] + "." + partes[1]), []
    return Decimal(t), []


# --- Power -----------------------------------------------------------------------------

REGIMENES = ("COP", "PRP", "LTP", "ESP", "DCP")  # ISO 8528-1 ratings

_UNIDADES_POTENCIA = {
    "kw": ("kW", 1, None),
    "kwe": ("kW", 1, "kWe (eléctricos) se toma como kW"),
    "mw": ("kW", 1000, "MW → kW (× 1.000, conversión exacta)"),
    "mwe": ("kW", 1000, "MWe → kW (× 1.000, conversión exacta)"),
    "kva": ("kVA", 1, None),
    "mva": ("kVA", 1000, "MVA → kVA (× 1.000, conversión exacta)"),
    "kwm": ("kWm", 1, "kWm es potencia mecánica del motor, no potencia eléctrica"),
}

_RE_POTENCIA = re.compile(
    rf"(?P<num>{NUM})[ \t]*(?P<unidad>(?i:MVA|kVA|MWe|MW|kWe|kWm|kW))(?![A-Za-z])"
    r"(?:[ \t]*\(?[ \t]*(?P<regimen>COP|PRP|LTP|ESP|DCP)\b\)?)?"
)
# A rating token elsewhere in the same line. "COP" is also the ISO code of the Colombian
# peso, so a token next to a number is treated as a currency, not as a rating.
_RE_REGIMEN_SUELTO = re.compile(r"(?<!\d)(?<!\d[ \t])\b(COP|PRP|LTP|ESP|DCP)\b(?![ \t]*\d)")


def potencias(texto: str) -> list[Hallazgo]:
    regimenes_linea = sorted(set(_RE_REGIMEN_SUELTO.findall(texto)))
    hallazgos = []
    for m in _RE_POTENCIA.finditer(texto):
        numero, notas = parse_numero(m["num"])
        unidad, factor, nota_unidad = _UNIDADES_POTENCIA[m["unidad"].lower()]
        if nota_unidad:
            notas.append(nota_unidad)
        regimen = m["regimen"]
        if regimen is None and len(regimenes_linea) == 1:
            regimen = regimenes_linea[0]
            notas.append(f"régimen {regimen} tomado de la misma línea")
        elif regimen is None and len(regimenes_linea) > 1:
            notas.append(f"la línea menciona varios regímenes ({', '.join(regimenes_linea)}): no se asigna ninguno")
        elif regimen is None:
            notas.append("régimen no indicado")
        valor = Potencia(numero * factor, unidad, regimen)
        hallazgos.append(Hallazgo(valor, m.start(), m.end(), notas))
    return hallazgos


# --- Money -----------------------------------------------------------------------------

# ISO 4217 codes accepted next to an amount. "COP" (Colombian peso) shares its letters with
# the COP power rating: here it only counts when it sits right next to a number.
_CODIGOS = ("USD", "EUR", "ARS", "BRL", "CLP", "COP", "MXN", "PEN", "UYU", "GBP")
_SIMBOLOS = {"US$": "USD", "U$S": "USD", "€": "EUR"}
_MONEDA = r"(?:US\$|U\$S|€|(?<![A-Za-z])(?:" + "|".join(_CODIGOS) + r")(?![A-Za-z]))"

_RE_DINERO = re.compile(
    rf"(?P<m1>{_MONEDA})[ \t]*(?P<n1>{NUM})"
    rf"|(?P<n2>{NUM})[ \t]*(?P<m2>{_MONEDA})"
    rf"|(?<![A-Za-z$])\$[ \t]*(?P<n3>{NUM})"
)


def importes(texto: str) -> list[Hallazgo]:
    hallazgos = []
    for m in _RE_DINERO.finditer(texto):
        simbolo = m["m1"] or m["m2"]
        numero, notas = parse_numero(m["n1"] or m["n2"] or m["n3"])
        if simbolo:
            moneda = _SIMBOLOS.get(simbolo, simbolo)
        else:
            moneda = "?"
            notas.append("símbolo «$» sin código de moneda: puede ser USD u otra moneda")
        hallazgos.append(Hallazgo(Dinero(numero, moneda), m.start(), m.end(), notas))
    return hallazgos


# --- Durations -------------------------------------------------------------------------

_RE_DURACION = re.compile(
    rf"(?P<num>{NUM})[ \t]*(?:(?P<pre>business|working|calendar)[ \t]+)?"
    r"(?P<unidad>d[ií]as?|days?|semanas?|weeks?|mes(?:es)?|months?|a[ñn]os?|years?)\b"
    r"(?:[ \t]+(?P<post>h[áa]biles|corridos|calendario|naturales))?",
    re.IGNORECASE,
)

_CALIFICADORES = {
    "business": "hábiles",
    "working": "hábiles",
    "hábiles": "hábiles",
    "habiles": "hábiles",
    "calendar": "corridos",
    "corridos": "corridos",
    "calendario": "corridos",
    "naturales": "corridos",
}


def _unidad_tiempo(token: str) -> tuple[str, int, str | None]:
    t = token.lower()
    if t.startswith(("d", "day")):
        return "días", 1, None
    if t.startswith(("semana", "week")):
        return "días", 7, "semanas → días (× 7, conversión exacta)"
    if t.startswith(("mes", "month")):
        return "meses", 1, None
    return "meses", 12, "años → meses (× 12, conversión exacta)"


def duraciones(texto: str) -> list[Hallazgo]:
    hallazgos = []
    for m in _RE_DURACION.finditer(texto):
        numero, notas = parse_numero(m["num"])
        unidad, factor, nota = _unidad_tiempo(m["unidad"])
        if nota:
            notas.append(nota)
        calificador_crudo = (m["pre"] or m["post"] or "").lower()
        calificador = _CALIFICADORES.get(calificador_crudo)
        hallazgos.append(Hallazgo(Duracion(numero * factor, unidad, calificador), m.start(), m.end(), notas))
    return hallazgos


# --- Labels and text fields ------------------------------------------------------------

ETIQUETAS = {
    "plazo_entrega": re.compile(r"\b(?:entrega|delivery|lead[ \t]*time)\b", re.IGNORECASE),
    "garantia": re.compile(r"\b(?:garant[ií]as?|warrant(?:y|ies)|guarantee)\b", re.IGNORECASE),
}

_RE_PROVEEDOR = re.compile(r"(?i:\b(?:proveedor|supplier))[ \t]*:?[ \t]+(?P<id>[A-Z0-9][A-Za-z0-9-]*)")
_RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_RE_REFERENCIA = re.compile(
    r"(?i:\b(?:cotizaci[oó]n|propuesta(?:[ \t]+comercial)?|quotation|quote|ref\.?))"
    r"[ \t]*(?i:n\.?[º°o][ \t]*|nro\.?[ \t]*|\#[ \t]*)?:?[ \t]*(?P<ref>[A-Z0-9]+(?:-[A-Z0-9]+)+)"
)


def proveedores(texto: str) -> list[Hallazgo]:
    return [Hallazgo(Texto(m["id"].upper()), m.start(), m.end()) for m in _RE_PROVEEDOR.finditer(texto)]


def correos(texto: str) -> list[Hallazgo]:
    return [Hallazgo(Texto(m[0].lower()), m.start(), m.end()) for m in _RE_EMAIL.finditer(texto)]


def referencias(texto: str) -> list[Hallazgo]:
    return [Hallazgo(Texto(m["ref"]), m.start("ref"), m.end("ref")) for m in _RE_REFERENCIA.finditer(texto)]
