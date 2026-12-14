"""Rule-based extractor: deterministic, offline, free. It is the default extractor."""

from __future__ import annotations

from . import parseo
from .modelos import Campo, Documento, Fuente, Mencion, Potencia

CAMPOS = ("proveedor", "potencia", "precio", "plazo_entrega", "garantia", "contacto", "referencia")
MULTIVALOR = {"potencia"}  # a quote may state several ratings ("1.500 kVA / 1.200 kW PRP")

# Fields whose value is located by its own shape (a unit, a currency, an e-mail address),
# not by a label: the parser runs on every line.
_PARSERS = {
    "proveedor": parseo.proveedores,
    "potencia": parseo.potencias,
    "precio": parseo.importes,
    "contacto": parseo.correos,
    "referencia": parseo.referencias,
}


def fuente(doc: Documento, n_linea: int, inicio: int, fin: int) -> Fuente:
    linea = doc.lineas[n_linea - 1]
    return Fuente(doc.archivo, n_linea, inicio + 1, fin, linea[inicio:fin])


def extraer_reglas(doc: Documento) -> dict[str, Campo]:
    menciones: dict[str, list[Mencion]] = {c: [] for c in CAMPOS}
    for n, linea in enumerate(doc.lineas, 1):
        for campo, parser in _PARSERS.items():
            for h in parser(linea):
                menciones[campo].append(Mencion(h.valor, fuente(doc, n, h.inicio, h.fin), h.notas))
        _duraciones_con_etiqueta(doc, n, linea, menciones)
    return {c: consolidar(c, menciones[c]) for c in CAMPOS}


def _duraciones_con_etiqueta(doc: Documento, n: int, linea: str, menciones: dict[str, list[Mencion]]) -> None:
    """Delivery time and warranty are both durations, so the label decides which is which.
    Each duration goes to the nearest preceding label in the line, or to the next one."""
    etiquetas = [
        (campo, m.start(), m.end()) for campo, rx in parseo.ETIQUETAS.items() for m in rx.finditer(linea)
    ]
    if not etiquetas:
        return
    con_valor = set()
    for h in parseo.duraciones(linea):
        antes = [e for e in etiquetas if e[2] <= h.inicio]
        despues = [e for e in etiquetas if e[1] >= h.fin]
        if antes:
            campo = max(antes, key=lambda e: e[2])[0]
        elif despues:
            campo = min(despues, key=lambda e: e[1])[0]
        else:
            continue
        if campo == "plazo_entrega" and h.valor.unidad == "meses":
            h.notas.append("plazo en meses: no se convierte a días (los meses no tienen duración fija)")
        menciones[campo].append(Mencion(h.valor, fuente(doc, n, h.inicio, h.fin), h.notas))
        con_valor.add(campo)
    for campo in {e[0] for e in etiquetas} - con_valor:
        # Label without a number ("Garantía: según fabricante"): keep the line as evidence.
        texto = linea.strip()
        inicio = linea.index(texto)
        menciones[campo].append(
            Mencion(None, fuente(doc, n, inicio, inicio + len(texto)), ["se menciona sin un plazo numérico"])
        )


def consolidar(nombre: str, menciones: list[Mencion]) -> Campo:
    """Decide a field's state from all its mentions. Never picks between different values."""
    con_valor = [m for m in menciones if m.valor is not None]
    if not con_valor:
        return Campo(nombre, "faltante", menciones)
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
