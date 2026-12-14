"""Rule-based extractor: deterministic, offline, free. It is the default extractor."""

from __future__ import annotations

import bisect

from . import parseo
from .modelos import Campo, Dinero, Documento, Fuente, Mencion, Potencia

CAMPOS = ("proveedor", "potencia", "precio", "plazo_entrega", "garantia", "contacto", "referencia")
MULTIVALOR = {"potencia"}  # a quote may state several ratings ("1.500 kVA / 1.200 kW PRP")

# Fields whose value is located by its own shape (a unit, a currency, an e-mail address),
# not by a label: the parser runs on every line.
_PARSERS = {
    "proveedor": parseo.proveedores,
    "potencia": parseo.potencias,
    "contacto": parseo.correos,
    "referencia": parseo.referencias,
}


def fuente(doc: Documento, n_linea: int, inicio: int, fin: int) -> Fuente:
    linea = doc.lineas[n_linea - 1]
    return Fuente(doc.archivo, n_linea, inicio + 1, fin, linea[inicio:fin])


def _mencion(doc: Documento, n: int, h: parseo.Hallazgo) -> Mencion:
    return Mencion(h.valor, fuente(doc, n, h.inicio, h.fin), h.notas, duda=h.duda)


def extraer_reglas(doc: Documento) -> dict[str, Campo]:
    menciones: dict[str, list[Mencion]] = {c: [] for c in CAMPOS}
    for n, linea in enumerate(doc.lineas, 1):
        for campo, parser in _PARSERS.items():
            menciones[campo].extend(_mencion(doc, n, h) for h in parser(linea))
        partes = parseo.clausulas(linea)
        menciones["precio"].extend(_importes(doc, n, linea, partes))
        _duraciones_con_etiqueta(doc, n, linea, partes, menciones)
    return {c: consolidar(c, menciones[c]) for c in CAMPOS}


def _importes(doc: Documento, n: int, linea: str, partes: list[parseo.Clausula]) -> list[Mencion]:
    """Amounts in the line. One that follows a payment or validity word ("anticipo de
    USD 55.500") is kept as evidence without a value: it is not the offer's total price."""
    resultado = []
    for h in parseo.importes(linea):
        m = _mencion(doc, n, h)
        if parseo.clausula_de(partes, h.inicio).excluye(h.inicio):
            m = Mencion(None, m.fuente, m.notas + ["importe de la forma de pago o de la validez: no es el precio total"])
        resultado.append(m)
    return resultado


def menciones_en_lugar(doc: Documento, campo: str, lugar: Fuente) -> tuple[list[Mencion], bool]:
    """What the rules read inside a span of a line. Used to check an LLM citation: the
    parser runs on the whole line (so it keeps the context the rules see) and only values
    that lie entirely inside the span are returned. The flag is True when the span cuts
    through a value ("USD 1" inside "USD 185.000"): such a citation is not valid."""
    linea = doc.lineas[lugar.linea - 1]
    ini, fin = lugar.col_inicio - 1, lugar.col_fin
    partes = parseo.clausulas(linea)
    if campo == "precio":
        todas = _importes(doc, lugar.linea, linea, partes)
    elif campo in ("plazo_entrega", "garantia"):
        todas = [
            _mencion(doc, lugar.linea, h) if not parseo.clausula_de(partes, h.inicio).excluye(h.inicio)
            else Mencion(None, fuente(doc, lugar.linea, h.inicio, h.fin), ["sigue a una palabra de pago o de validez: no es este campo"])
            for h in parseo.duraciones(linea)
        ]
    else:
        todas = [_mencion(doc, lugar.linea, h) for h in _PARSERS[campo](linea)]
    dentro, cortadas = [], False
    for m in todas:
        a, b = m.fuente.col_inicio - 1, m.fuente.col_fin
        if ini <= a and b <= fin:
            dentro.append(m)
        elif a < fin and b > ini:
            cortadas = True
    return dentro, cortadas


def _duraciones_con_etiqueta(
    doc: Documento, n: int, linea: str, partes: list[parseo.Clausula], menciones: dict[str, list[Mencion]]
) -> None:
    """Delivery time and warranty are both durations, so the label decides which is which.

    A duration goes to the closest label in its own clause ("con 35 días de entrega y 24
    meses de garantía"). In a clause without a label it goes to the nearest preceding label
    of the line, or else the next one. Durations and labels that follow a payment or
    validity word ("saldo a 30 días de la entrega") are ignored."""
    etiquetas = sorted(
        (m.start(), m.end(), campo)
        for campo, rx in parseo.ETIQUETAS.items()
        for m in rx.finditer(linea)
        if not parseo.clausula_de(partes, m.start()).excluye(m.start())
    )
    if not etiquetas:
        return
    inicios = [e[0] for e in etiquetas]
    fines = [e[1] for e in etiquetas]

    def anterior(posicion: int, desde: int) -> tuple | None:
        i = bisect.bisect_right(fines, posicion) - 1
        return etiquetas[i] if i >= 0 and etiquetas[i][0] >= desde else None

    def siguiente(posicion: int, hasta: int) -> tuple | None:
        j = bisect.bisect_left(inicios, posicion)
        return etiquetas[j] if j < len(etiquetas) and etiquetas[j][1] <= hasta else None

    con_valor = set()
    for h in parseo.duraciones(linea):
        clausula = parseo.clausula_de(partes, h.inicio)
        if clausula.excluye(h.inicio):
            continue
        antes = anterior(h.inicio, clausula.inicio)
        despues = siguiente(h.fin, clausula.fin)
        if antes and despues:
            elegida = antes if h.inicio - antes[1] <= despues[0] - h.fin else despues
        else:
            elegida = antes or despues or anterior(h.inicio, 0) or siguiente(h.fin, len(linea))
        if elegida is None:
            continue
        campo = elegida[2]
        if campo == "plazo_entrega" and h.valor.unidad == "meses":
            h.notas.append("plazo en meses: no se convierte a días (los meses no tienen duración fija)")
        menciones[campo].append(_mencion(doc, n, h))
        con_valor.add(campo)
    # A label that opens its clause and got no number ("Garantía: según fabricante",
    # "Entrega inmediata"): keep the line as evidence that the field is mentioned.
    primeras = {}
    for inicio, _, campo in etiquetas:
        primeras.setdefault(parseo.clausula_de(partes, inicio), campo)
    for campo in set(primeras.values()) - con_valor:
        texto = linea.strip()
        inicio = linea.index(texto)
        menciones[campo].append(
            Mencion(None, fuente(doc, n, inicio, inicio + len(texto)), ["se menciona sin un plazo numérico"])
        )


def _separar_impuestos(menciones: list[Mencion]) -> list[Mencion]:
    """'USD 185.000 + IVA (USD 204.425 IVA incluido)': two amounts that the document itself
    labels as net and gross are one price, not a conflict. The net amount is compared; the
    gross one stays as evidence. Anything less explicit is left as it is."""
    con_valor = [m for m in menciones if isinstance(m.valor, Dinero)]
    netos = {m.valor.canonico() for m in con_valor if m.valor.impuesto == "sin IVA"}
    brutos = [m for m in con_valor if m.valor.impuesto == "con IVA"]
    if len(netos) != 1 or not brutos or any(m.valor.impuesto is None for m in con_valor):
        return menciones
    neto = next(iter(netos))
    return [
        Mencion(None, m.fuente, m.notas + [f"importe con IVA incluido: se compara el importe sin IVA ({neto})"], m.origen)
        if m in brutos else m
        for m in menciones
    ]


def consolidar(nombre: str, menciones: list[Mencion]) -> Campo:
    """Decide a field's state from all its mentions. Never picks between different values,
    and never decides a reading the text leaves open."""
    if nombre == "precio":
        menciones = _separar_impuestos(menciones)
    con_valor = [m for m in menciones if m.valor is not None]
    if not con_valor:
        return Campo(nombre, "faltante", menciones)
    dudas = [m.duda for m in con_valor if m.duda]
    if dudas:
        return Campo(nombre, "conflicto", menciones, list(dict.fromkeys(dudas)))
    if nombre in MULTIVALOR:
        por_clave: dict[tuple, set[str]] = {}
        for m in con_valor:
            assert isinstance(m.valor, Potencia)
            por_clave.setdefault((m.valor.unidad, m.valor.regimen), set()).add(m.valor.canonico())
        choques = sorted(v for vs in por_clave.values() if len(vs) > 1 for v in vs)
        if choques:
            return Campo(nombre, "conflicto", menciones, [f"valores distintos para la misma unidad y régimen: {'; '.join(choques)}"])
        return Campo(nombre, "ok", menciones)
    distintos = sorted({m.valor.canonico() for m in con_valor})
    if len(distintos) > 1:
        return Campo(nombre, "conflicto", menciones, [f"valores distintos en el documento: {'; '.join(distintos)}"])
    return Campo(nombre, "ok", menciones)
