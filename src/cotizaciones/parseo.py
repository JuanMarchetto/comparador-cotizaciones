"""Deterministic parsers for numbers, power, money and durations.

Each parser reads a fragment of text and returns values together with the character span
they came from. Both extractors use these parsers: the rule-based extractor runs them on
every line, and the LLM extractor runs them on the span the model cites. A number therefore
always comes out of the document text, never out of the model's answer.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field
from decimal import Decimal

from .formato import plano
from .modelos import Dinero, Duracion, Potencia, Texto, Valor

# Characters used to group thousands with a space: the RAE and the SI recommend it
# ("1 200"), and word processors often insert a non-breaking or a thin space.
_ESPACIOS_MILES = " \u00a0\u202f\u2009"
_ESP = "[ \t\u00a0\u202f]"  # space allowed between a number and its unit or currency

# A number with optional thousands grouping and an optional decimal part: Spanish
# (1.200,50), English (1,200.50) or space-grouped (1 200,50). The lookarounds stop a match
# from starting or ending in the middle of a longer number.
NUM = (
    r"(?<![\d.,])(?:\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?"
    rf"|(?<!\d[{_ESPACIOS_MILES}])\d{{1,3}}(?:[{_ESPACIOS_MILES}]\d{{3}})+(?:[.,]\d+)?"
    r"|\d+(?:[.,]\d+)?)(?!\d)"
)


@dataclass
class Hallazgo:
    valor: Valor | None
    inicio: int  # 0-based offset in the fragment
    fin: int  # exclusive
    notas: list[str] = field(default_factory=list)
    # Set when the text admits more than one reading. The field then goes to a person and
    # to the supplier instead of being decided by the parser.
    duda: str | None = None


def leer_numero(texto: str) -> tuple[Decimal, list[str], str | None]:
    """Parse '1.200', '1,250', '1 200', '185.000,00' or '170,000.50' into a Decimal.

    Returns the value, notes about how it was read, and a doubt when the text is genuinely
    ambiguous. A single separator followed by exactly three digits is read as a thousands
    separator: that reading is written down ('1.200' is 1.2 in English notation).
    """
    t = texto.strip()
    if any(c in t for c in _ESPACIOS_MILES):
        limpio = re.sub(f"[{_ESPACIOS_MILES}]", "", t)
        valor = Decimal(limpio.replace(",", "."))  # with space grouping, '.' or ',' is decimal
        return valor, [f"«{' '.join(t.split())}» se leyó como {plano(valor)} (espacio como separador de miles)"], None
    if "." in t and "," in t:
        decimal_sep = "." if t.rfind(".") > t.rfind(",") else ","
        grupo_sep = "," if decimal_sep == "." else "."
        entero, fraccion = t.rsplit(decimal_sep, 1)
        return Decimal(entero.replace(grupo_sep, "") + "." + fraccion), [], None
    for sep in ".,":
        if sep not in t:
            continue
        partes = t.split(sep)
        if len(partes) > 2:
            if all(len(p) == 3 for p in partes[1:]):  # 1.200.000
                return Decimal("".join(partes)), [], None
            # 185.000.00: the same sign for thousands and decimals.
            valor = Decimal("".join(partes[:-1]) + "." + partes[-1])
            return valor, [], f"«{t}» usa el mismo signo para miles y decimales: el importe no es seguro"
        if len(partes[1]) == 3:
            valor = Decimal("".join(partes))
            nombre = "punto" if sep == "." else "coma"
            return valor, [f"«{t}» se leyó como {plano(valor)} ({nombre} como separador de miles, no decimal)"], None
        return Decimal(partes[0] + "." + partes[1]), [], None
    return Decimal(t), [], None


def parse_numero(texto: str) -> tuple[Decimal, list[str]]:
    valor, notas, duda = leer_numero(texto)
    return valor, notas + ([duda] if duda else [])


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

_UNIDAD = r"(?i:MVA|kVA|MWe|MW|kWe|kWm|kW)"
_RE_POTENCIA = re.compile(
    rf"(?P<num>{NUM}){_ESP}*(?P<unidad>{_UNIDAD})(?![A-Za-z])"
    rf"(?:{_ESP}*\(?{_ESP}*(?P<regimen>COP|PRP|LTP|ESP|DCP)\b\)?)?"
)
# A rating token elsewhere in the same line. "COP" is also the ISO code of the Colombian
# peso, so a token next to a number is treated as a currency, not as a rating.
_RE_REGIMEN_SUELTO = re.compile(r"(?<!\d)(?<!\d[ \t])\b(COP|PRP|LTP|ESP|DCP)\b(?![ \t]*\d)")


def potencias(texto: str) -> list[Hallazgo]:
    regimenes_linea = sorted(set(_RE_REGIMEN_SUELTO.findall(texto)))
    hallazgos = []
    for m in _RE_POTENCIA.finditer(texto):
        numero, notas, duda = leer_numero(m["num"])
        unidad, factor, nota_unidad = _UNIDADES_POTENCIA[m["unidad"].lower()]
        if nota_unidad:
            notas.append(nota_unidad)
        if factor == 1000 and re.fullmatch(r"\d{1,3}[.,]\d{3}", m["num"]):
            # "1.150 MW": read as thousands it is over 1.000 MW, which no generating set
            # reaches; read as a decimal it is 1,15 MW. The notation decides, so ask.
            duda = (
                f"«{m['num']} {m['unidad']}» admite dos lecturas: {plano(numero * factor)} {unidad} "
                f"o {plano(numero * factor / 1000)} {unidad}, según la notación"
            )
        regimen = m["regimen"]
        if regimen is None and len(regimenes_linea) == 1:
            regimen = regimenes_linea[0]
            notas.append(f"régimen {regimen} tomado de la misma línea")
        elif regimen is None and len(regimenes_linea) > 1:
            notas.append(f"la línea menciona varios regímenes ({', '.join(regimenes_linea)}): no se asigna ninguno")
        elif regimen is None:
            notas.append("régimen no indicado")
        valor = Potencia(numero * factor, unidad, regimen)
        hallazgos.append(Hallazgo(valor, m.start(), m.end(), notas, duda))
    return hallazgos


# --- Money -----------------------------------------------------------------------------

# ISO 4217 codes accepted next to an amount. "COP" (Colombian peso) shares its letters with
# the COP power rating: here it only counts when it sits right next to a number.
_CODIGOS = ("USD", "EUR", "ARS", "BRL", "CLP", "COP", "MXN", "PEN", "UYU", "GBP")
_SIMBOLOS = {"US$": "USD", "U$S": "USD", "€": "EUR"}
_MONEDA = r"(?:US\$|U\$S|€|(?<![A-Za-z])(?:" + "|".join(_CODIGOS) + r")(?![A-Za-z]))"

_RE_DINERO = re.compile(
    rf"(?P<m1>{_MONEDA}){_ESP}*(?P<n1>{NUM})"
    rf"|(?P<n2>{NUM}){_ESP}*(?P<m2>{_MONEDA})"
    rf"|(?<![A-Za-z$])\${_ESP}*(?P<n3>{NUM})"
)
# "1.200 kW COP 400 V": a COP right after a power unit is the rating, not the peso.
_RE_UNIDAD_PREVIA = re.compile(rf"{_UNIDAD}\)?{_ESP}*\(?{_ESP}*$")
# "400 V COP 50 Hz", "COP 1.250 kW": a number followed by a unit is not an amount of pesos.
_RE_UNIDAD_SIGUIENTE = re.compile(rf"{_ESP}*(?:{_UNIDAD}|k?V|Hz|rpm)(?![A-Za-z])")
# What the document says about tax right after an amount.
_RE_SIN_IVA = re.compile(r"(?i)^\s*(?:\+\s*(?:IVA|VAT)|m[aá]s\s+IVA|sin\s+IVA|neto|excl\.?\s*(?:IVA|VAT)|\(?\s*IVA\s+no\s+incluido)")
_RE_CON_IVA = re.compile(r"(?i)^\s*(?:\(?\s*(?:IVA|VAT)\s+incl(?:uido|\.|uded)?|con\s+IVA|incl\.?\s*(?:IVA|VAT))")


def importes(texto: str) -> list[Hallazgo]:
    hallazgos = []
    for m in _RE_DINERO.finditer(texto):
        simbolo = m["m1"] or m["m2"]
        if m["m1"] == "COP" and (
            _RE_UNIDAD_PREVIA.search(texto[max(0, m.start() - 12):m.start()])
            or _RE_UNIDAD_SIGUIENTE.match(texto, m.end())
        ):
            continue
        numero, notas, duda = leer_numero(m["n1"] or m["n2"] or m["n3"])
        if simbolo:
            moneda = _SIMBOLOS.get(simbolo, simbolo)
        else:
            moneda = "?"
            notas.append("símbolo «$» sin código de moneda: puede ser USD u otra moneda")
        siguiente = texto[m.end():m.end() + 24]
        impuesto = "sin IVA" if _RE_SIN_IVA.match(siguiente) else "con IVA" if _RE_CON_IVA.match(siguiente) else None
        hallazgos.append(Hallazgo(Dinero(numero, moneda, impuesto), m.start(), m.end(), notas, duda))
    return hallazgos


# --- Durations -------------------------------------------------------------------------

_RE_DURACION = re.compile(
    rf"(?P<num>{NUM}){_ESP}*(?:(?P<pre>business|working|calendar)[ \t]+)?"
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
        numero, notas, duda = leer_numero(m["num"])
        unidad, factor, nota = _unidad_tiempo(m["unidad"])
        if nota:
            notas.append(nota)
        calificador_crudo = (m["pre"] or m["post"] or "").lower()
        calificador = _CALIFICADORES.get(calificador_crudo)
        hallazgos.append(Hallazgo(Duracion(numero * factor, unidad, calificador), m.start(), m.end(), notas, duda))
    return hallazgos


# --- Labels and text fields ------------------------------------------------------------

ETIQUETAS = {
    "plazo_entrega": re.compile(r"\b(?:entrega|delivery|lead[ \t]*time)\b", re.IGNORECASE),
    "garantia": re.compile(r"\b(?:garant[ií]as?|warrant(?:y|ies)|guarantee)\b", re.IGNORECASE),
}

# A supplier name: words that start with a capital letter or a digit, joined by single
# spaces and a few lowercase connectors ("Generadores del Sur S.R.L."). It stops at
# punctuation such as " - " or at table padding.
_PALABRA = r"[A-ZÁÉÍÓÚÜÑ0-9][\w.&'-]*"
_RE_PROVEEDOR = re.compile(
    r"(?i:\b(?:proveedor|supplier))[ \t]*(?::[ \t]*)?(?<=[ \t:])"
    rf"(?P<id>{_PALABRA}(?:[ ](?:(?:de|del|la|las|los|y|e|of|and)[ ])?{_PALABRA})*)"
)
# Bounded and anchored on the left, so a long run of letters cannot make it backtrack.
_RE_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}")
_RE_REFERENCIA = re.compile(
    r"(?i:\b(?:cotizaci[oó]n|propuesta(?:[ \t]+comercial)?|quotation|quote|ref\.?))"
    r"[ \t]*(?:(?i:n\.?[º°o]|nro\.?|\#)[ \t]*)?(?::[ \t]*)?(?P<ref>[A-Z0-9]+(?:-[A-Z0-9]+)+)"
)


def proveedores(texto: str) -> list[Hallazgo]:
    hallazgos = []
    for m in _RE_PROVEEDOR.finditer(texto):
        nombre, fin = m["id"], m.end()
        ultima = nombre.split()[-1]
        if nombre.endswith(".") and "." not in ultima[:-1]:  # "Proveedor A." ends a sentence; "S.A." stays
            nombre, fin = nombre[:-1], fin - 1
        hallazgos.append(Hallazgo(Texto(nombre.upper()), m.start(), fin))
    return hallazgos


def correos(texto: str) -> list[Hallazgo]:
    if "@" not in texto:
        return []
    return [Hallazgo(Texto(m[0].lower()), m.start(), m.end()) for m in _RE_EMAIL.finditer(texto)]


def referencias(texto: str) -> list[Hallazgo]:
    return [Hallazgo(Texto(m["ref"]), m.start("ref"), m.end("ref")) for m in _RE_REFERENCIA.finditer(texto)]


# --- Clauses ---------------------------------------------------------------------------

# A line is split into clauses at ", ", "; ", ". ", " y ", " - " and "|". Durations and
# labels are matched within a clause first: "con 35 días de entrega y 24 meses de garantía".
_RE_CORTE = re.compile(r"[,;](?=\s)|\.(?=\s|$)|\s(?:y|e|and)\s|\s[-–—]\s|\|")
# Words after which a number belongs to payment terms or to the offer's validity, not to
# the price, the delivery time or the warranty: "saldo a 30 días de la entrega".
_RE_OTRO_CONCEPTO = re.compile(
    r"(?i)\b(?:pagos?|saldo|anticipo|adelanto|factura\w*|payments?|invoice\w*|validez|v[aá]lid[ao]|validity|valid)\b"
)


@dataclass(frozen=True)
class Clausula:
    inicio: int
    fin: int
    otro_concepto: int | None  # offset of the first payment/validity word, if any

    def excluye(self, posicion: int) -> bool:
        """True when a value at this offset comes after a payment or validity word."""
        return self.otro_concepto is not None and self.otro_concepto < posicion


def _titulo_de_otro_concepto(linea: str, primer_corte: int) -> int | None:
    """A heading such as "Forma de pago:" or "Validez de la oferta:" covers the whole line,
    past any " y ": "Forma de pago: 50% con la orden y 50% contra entrega a 30 días".
    Only a short label that opens the line counts, so "Entrega 21 días, pago: contado"
    keeps its delivery time."""
    dos_puntos = linea.find(":")
    if not 0 < dos_puntos <= 40 or primer_corte <= dos_puntos:
        return None
    m = _RE_OTRO_CONCEPTO.search(linea, 0, dos_puntos)
    return m.start() if m else None


def clausulas(linea: str) -> list[Clausula]:
    cortes = [0] + [m.end() for m in _RE_CORTE.finditer(linea)] + [len(linea)]
    titulo = _titulo_de_otro_concepto(linea, cortes[1])
    resultado = []
    for inicio, fin in zip(cortes, cortes[1:]):
        m = _RE_OTRO_CONCEPTO.search(linea, inicio, fin)
        otro = titulo if titulo is not None else (m.start() if m else None)
        resultado.append(Clausula(inicio, fin, otro))
    return resultado


def clausula_de(partes: list[Clausula], posicion: int) -> Clausula:
    inicios = [c.inicio for c in partes]
    return partes[max(0, bisect.bisect_right(inicios, posicion) - 1)]
