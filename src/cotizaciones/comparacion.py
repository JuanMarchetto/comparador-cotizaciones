"""Duplicates, completeness and comparison against the request.

The rule that matters most lives in `evaluar_potencia`: a declared power is compared only
when it has the same unit and the same rating as the requirement. Nothing is converted
between kVA and kW, or between ratings (PRP, COP, ...), because that needs data the quote
does not state (power factor, the manufacturer's rating curve). A mention that only repeats
the buyer's request ("Ref.: su pedido de 1.200 kW COP") is not the offered power.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from .extraccion import consolidar
from .formato import es, es_tasa, redondear_dinero, y
from .modelos import Campo, Cotizacion, Dinero, Duracion, Mencion, Potencia, Registro, Requisito, Solicitud

NOMBRES = {
    "proveedor": "proveedor",
    "potencia": "potencia",
    "precio": "precio",
    "plazo_entrega": "plazo de entrega",
    "garantia": "garantía",
    "contacto": "contacto",
    "referencia": "referencia",
}
_HUELLA = ("potencia", "precio", "plazo_entrega", "garantia")


@dataclass
class Evaluacion:
    id: str
    potencia: str  # "cumple" | "no_cumple" | "no_comparable" | "sin_dato" | "conflicto"
    potencia_motivos: list[str] = field(default_factory=list)
    potencia_usada: Mencion | None = None
    precio: Decimal | None = None  # in the request's currency
    precio_nota: str | None = None
    faltantes: list[str] = field(default_factory=list)
    conflictos: list[str] = field(default_factory=list)
    revisar: list[str] = field(default_factory=list)  # only one extractor found it (LLM mode)

    def pendientes(self) -> str:
        """What still has to be resolved before this offer can be awarded, or ''."""
        partes = [f"falta {NOMBRES[f]}" for f in self.faltantes]
        partes += [f"{NOMBRES[f]} en conflicto" for f in self.conflictos]
        partes += [f"{NOMBRES[f]} a verificar" for f in self.revisar]
        return ", ".join(partes)


def plazo(cot: Cotizacion) -> Duracion | None:
    v = cot.campos["plazo_entrega"].valor()
    return v if isinstance(v, Duracion) and v.unidad == "días" else None


def entrega_antes(a: Duracion | None, b: Duracion | None) -> bool:
    """Only plazos with the same qualifier are compared: 15 business days is not less than
    18 calendar days."""
    return a is not None and b is not None and a.calificador == b.calificador and a.cantidad < b.cantidad


@dataclass
class Comparacion:
    evaluaciones: dict[str, Evaluacion]
    ranking: list[str]  # ids of compliant quotes, cheapest first
    sensibilidad: list[str]
    opciones: list[str]
    sugerencia: str


# --- Duplicates ------------------------------------------------------------------------


def marcar_duplicados_exactos(cotizaciones: list[Cotizacion], registro: Registro) -> None:
    """Same bytes means same information: the copy is excluded, and the log keeps both."""
    primera: dict[str, Cotizacion] = {}
    for c in cotizaciones:
        original = primera.setdefault(c.documento.sha256, c)
        if original is not c:
            c.duplicado_de = original.id
            registro.agregar(
                "duplicados",
                "DUP-01",
                c.id,
                "excluida de la comparación",
                f"copia byte a byte de {original.id}: mismo SHA-256 ({c.documento.sha256[:12]}…)",
                [c.documento.archivo, original.documento.archivo],
            )


def _huella(c: Cotizacion) -> tuple:
    return tuple(tuple(v.canonico() for v in c.campos[n].valores()) for n in _HUELLA)


def marcar_duplicados_probables(unicas: list[Cotizacion], registro: Registro) -> None:
    """Different bytes, same supplier: either a re-sent copy or a revised offer. Both are
    flagged for a person; only an identical set of values is treated as a likely duplicate."""
    por_proveedor: dict[str, list[Cotizacion]] = {}
    for c in unicas:
        proveedor = c.campos["proveedor"].valor()
        if proveedor is not None:
            por_proveedor.setdefault(proveedor.canonico(), []).append(c)
    for proveedor, grupo in por_proveedor.items():
        for otra in grupo[1:]:
            primera = grupo[0]
            if _huella(otra) == _huella(primera):
                otra.posible_duplicado_de = primera.id
                registro.agregar(
                    "duplicados",
                    "DUP-02",
                    otra.id,
                    "posible duplicado: fuera del orden, marcado para confirmar",
                    f"mismo proveedor ({proveedor}) y mismos valores que {primera.id}, con contenido distinto",
                    [otra.documento.archivo, primera.documento.archivo],
                )
            else:
                aviso = f"el proveedor {proveedor} envió más de una cotización con valores distintos ({primera.id}, {otra.id}): confirmar cuál está vigente"
                primera.avisos.append(aviso)
                otra.avisos.append(aviso)
                registro.agregar(
                    "duplicados",
                    "DUP-03",
                    otra.id,
                    "se mantienen ambas; confirmar cuál está vigente",
                    aviso,
                    [otra.documento.archivo, primera.documento.archivo],
                )


# --- Power -----------------------------------------------------------------------------


def _motivo_unidad(unidad: str, requerida: str) -> str:
    if {unidad, requerida} == {"kVA", "kW"}:
        return (
            "kVA es potencia aparente y kW es potencia activa; pasar de una a otra exige el "
            "factor de potencia, que la oferta no declara."
        )
    if unidad == "kWm":
        return "kWm es potencia mecánica del motor; la eléctrica depende del rendimiento del alternador."
    return f"La unidad {unidad} no es {requerida}."


# Words that show a line is quoting the buyer's request, or saying the offer does not reach
# it: "RE: Solicitud ...", "Ref.: su pedido de al menos 1.200 kW COP", "no alcanza los ...".
_RE_ECO = re.compile(
    r"(?i)\b(?:solicit\w*|requ(?:eri|ir)\w*|requisito\w*|pedid[oa]s?|pliego|licitaci[oó]n|"
    r"al\s+menos|como\s+m[ií]nimo|no\s+alcanza\w*|no\s+llega\w*|request\w*|inquiry|at\s+least)\b"
    r"|(?:^|\s)(?:re|rv|fw|fwd)\s*:|\bref\.?\s*:"
)


def _es_lo_pedido(v: Potencia, req: Requisito) -> bool:
    return v.unidad == req.unidad and v.regimen == req.regimen and v.valor == req.minimo


def ecos_del_pedido(campo: Campo, req: Requisito, lineas: tuple[str, ...]) -> list[Mencion]:
    """Mentions equal to the requirement on a line that quotes the request or denies it."""
    return [
        m for m in campo.menciones
        if isinstance(m.valor, Potencia) and _es_lo_pedido(m.valor, req)
        and m.fuente.linea <= len(lineas) and _RE_ECO.search(lineas[m.fuente.linea - 1])
    ]


def apartar_ecos(campo: Campo, req: Requisito, lineas: tuple[str, ...]) -> Campo:
    """"RE: Solicitud de al menos 1.200 kW COP" next to "Potencia: 1.100 kW COP" reads as two
    values for the same rating, so extraction marks a conflict. If the conflict goes away
    once the lines that repeat the request are set aside, it was never about the offer. The
    echoes stay in the field, so the comparison can say why they were not used."""
    if campo.estado != "conflicto":
        return campo
    ecos = ecos_del_pedido(campo, req, lineas)
    if not ecos:
        return campo
    resto = consolidar(campo.nombre, [m for m in campo.menciones if m not in ecos])
    if resto.estado == "conflicto":
        return campo
    return Campo(campo.nombre, resto.estado, resto.menciones + ecos, resto.notas)


def evaluar_potencia(campo: Campo, req: Requisito, lineas: tuple[str, ...] = ()) -> tuple[str, list[str], Mencion | None]:
    if campo.estado == "faltante":
        return "sin_dato", ["el documento no declara potencia"], None
    if campo.estado == "conflicto":
        return "conflicto", list(campo.notas), None
    menciones = [m for m in campo.menciones if isinstance(m.valor, Potencia)]
    motivos = []
    ecos = ecos_del_pedido(campo, req, lineas)
    for m in ecos:
        motivos.append(f"«{lineas[m.fuente.linea - 1].strip()}» (línea {m.fuente.linea}) repite lo pedido: no se toma como potencia ofertada.")
    menciones = [m for m in menciones if m not in ecos]
    if not menciones:
        return "sin_dato", motivos + ["El documento no declara otra potencia."], None
    iguales = [m for m in menciones if m.valor.unidad == req.unidad and m.valor.regimen == req.regimen]
    if iguales:
        lineas_iguales = {m.fuente.linea for m in iguales}
        otras = [m for m in menciones if m not in iguales and m.fuente.linea not in lineas_iguales]
        if otras and all(_es_lo_pedido(m.valor, req) for m in iguales):
            # Exactly the requested figure, plus another power stated elsewhere: it may be
            # the equipment's rating or an echo of the request. Ask instead of deciding.
            citas = ", ".join(f"«{m.fuente.texto}»" for m in otras)
            motivos.append(
                f"Declara {citas} y, en otra línea, «{iguales[0].fuente.texto}», que coincide exactamente con lo "
                "pedido. No se puede saber si es la potencia del equipo o una cita del pedido."
            )
            return "conflicto", motivos, None
        m = iguales[0]
        cumple = m.valor.valor >= req.minimo
        signo = "≥" if cumple else "<"
        texto = f"{es(m.valor.valor)} {req.unidad} {req.regimen} {signo} {es(req.minimo)} {req.unidad} {req.regimen}"
        return ("cumple" if cumple else "no_cumple"), motivos + [texto], m
    for m in menciones:
        v = m.valor
        partes = []
        if v.unidad != req.unidad:
            partes.append(_motivo_unidad(v.unidad, req.unidad))
        if v.regimen is None:
            partes.append(f"No indica el régimen, y el requisito es {req.regimen}.")
        elif v.regimen != req.regimen:
            partes.append(
                f"El régimen {v.regimen} no es {req.regimen}; la potencia {req.regimen} la fija el "
                f"fabricante para cada equipo y no se deriva de la {v.regimen}."
            )
        motivos.append(f"«{m.fuente.texto}». " + " ".join(partes))
    return "no_comparable", motivos, None


# --- Whole comparison ------------------------------------------------------------------


def orden(ranking: list[str], evaluaciones: dict[str, Evaluacion]) -> str:
    """"A < C", and "A = C" for the same price: a tie is shown as a tie."""
    texto = ranking[0] if ranking else ""
    for antes, id_ in zip(ranking, ranking[1:]):
        texto += (" = " if evaluaciones[id_].precio == evaluaciones[antes].precio else " < ") + id_
    return texto


def comparar(cotizaciones: list[Cotizacion], sol: Solicitud, registro: Registro) -> Comparacion:
    vigentes = [c for c in cotizaciones if c.duplicado_de is None]
    por_id = {c.id: c for c in vigentes}
    evaluaciones: dict[str, Evaluacion] = {}

    for c in vigentes:
        c.campos["potencia"] = apartar_ecos(c.campos["potencia"], sol.requisito, c.documento.lineas)
        e = Evaluacion(c.id, "sin_dato")
        for nombre in sol.campos_requeridos:
            campo = c.campos[nombre]
            if campo.estado == "faltante":
                e.faltantes.append(nombre)
                motivo = "se menciona sin un valor utilizable" if campo.menciones else "no aparece en el documento"
                registro.agregar("completitud", "FAL-01", c.id, f"falta {NOMBRES[nombre]}", motivo, [m.fuente.ref() for m in campo.menciones])
            elif campo.estado == "conflicto":
                e.conflictos.append(nombre)
                registro.agregar("completitud", "EXT-02", c.id, f"{NOMBRES[nombre]} en conflicto: no se elige", "; ".join(campo.notas), [m.fuente.ref() for m in campo.menciones])
            elif campo.estado == "revisar":
                e.revisar.append(nombre)

        e.potencia, e.potencia_motivos, e.potencia_usada = evaluar_potencia(c.campos["potencia"], sol.requisito, c.documento.lineas)
        regla = {"cumple": "CMP-01", "no_cumple": "CMP-02", "no_comparable": "CMP-03", "sin_dato": "CMP-04", "conflicto": "CMP-04"}[e.potencia]
        evidencia = [m.fuente.ref() for m in c.campos["potencia"].menciones]
        registro.agregar("comparación", regla, c.id, e.potencia.replace("_", " "), " | ".join(e.potencia_motivos), evidencia)

        _evaluar_precio(c, e, sol, registro)
        evaluaciones[c.id] = e

    candidatas = [
        e for e in evaluaciones.values()
        if e.potencia == "cumple" and e.precio is not None and por_id[e.id].posible_duplicado_de is None
    ]
    candidatas.sort(key=lambda e: (e.precio, e.id))
    ranking = [e.id for e in candidatas]
    registro.agregar(
        "comparación",
        "ORD-01",
        "comparación",
        orden(ranking, evaluaciones) if ranking else "ninguna oferta cumple con precio comparable",
        f"orden por precio en {sol.moneda} solo entre las ofertas que cumplen; a igual precio no se desempata "
        "(plazo y garantía los pesa una persona); no es una adjudicación",
    )

    sensibilidad = _sensibilidad(candidatas, por_id, sol, registro)
    opciones = _opciones(ranking, evaluaciones, por_id, sol)
    sugerencia = _sugerencia(ranking, evaluaciones, por_id, sol)
    registro.agregar("comparación", "SUG-01", "comparación", "sugerencia no vinculante", sugerencia)
    return Comparacion(evaluaciones, ranking, sensibilidad, opciones, sugerencia)


def _evaluar_precio(c: Cotizacion, e: Evaluacion, sol: Solicitud, registro: Registro) -> None:
    campo = c.campos["precio"]
    v = campo.valor()
    if not isinstance(v, Dinero):
        e.precio_nota = "en conflicto" if campo.estado == "conflicto" else "sin dato"
        return
    refs = [f.ref() for f in campo.fuentes()]
    if v.moneda == sol.moneda:
        e.precio = v.monto
        return
    tasa = sol.tasa(v.moneda)
    if tasa is None:
        motivo = "la moneda no está indicada" if v.moneda == "?" else f"no hay tipo de cambio {v.moneda} → {sol.moneda} en la solicitud"
        e.precio_nota = f"no comparable: {motivo}"
        registro.agregar("comparación", "MON-02", c.id, "precio no comparable", motivo, refs)
        return
    e.precio = redondear_dinero(v.monto * tasa.tasa)
    e.precio_nota = f"{v.moneda} {es(v.monto)} × {es_tasa(tasa.tasa)} = {sol.moneda} {es(e.precio)}"
    registro.agregar("comparación", "MON-01", c.id, f"{sol.moneda} {es(e.precio)}", f"{e.precio_nota} (tasa: {tasa.fuente})", refs)


def _sensibilidad(candidatas: list[Evaluacion], por_id: dict[str, Cotizacion], sol: Solicitud, registro: Registro) -> list[str]:
    """For each compliant quote in a foreign currency, the exchange rate at which its
    position against each compliant quote in the request's currency flips."""
    textos = []
    for ext in candidatas:
        original = por_id[ext.id].campos["precio"].valor()
        if original.moneda == sol.moneda:
            continue
        tasa = sol.tasa(original.moneda)
        for local in candidatas:
            if por_id[local.id].campos["precio"].valor().moneda != sol.moneda:
                continue
            quiebre = local.precio / original.monto
            diferencia = ext.precio - local.precio
            par = f"1 {original.moneda} = {es_tasa(tasa.tasa)} {sol.moneda}"
            if diferencia > 0:
                texto = (
                    f"Con {par}, {ext.id} cuesta {sol.moneda} {es(diferencia)} más que {local.id}. "
                    f"{ext.id} pasaría a ser más barata si 1 {original.moneda} < {es(quiebre, 4)} {sol.moneda}."
                )
            elif diferencia < 0:
                texto = (
                    f"Con {par}, {ext.id} cuesta {sol.moneda} {es(-diferencia)} menos que {local.id}. "
                    f"Dejaría de serlo si 1 {original.moneda} > {es(quiebre, 4)} {sol.moneda}."
                )
            else:
                texto = (
                    f"Con {par}, {ext.id} cuesta lo mismo que {local.id}. Con una tasa mayor sería más cara; "
                    "con una menor, más barata."
                )
            textos.append(texto)
            evidencia = [f.ref() for cid in (ext.id, local.id) for f in por_id[cid].campos["precio"].fuentes()]
            registro.agregar("comparación", "ORD-02", f"{ext.id} vs {local.id}", f"quiebre en {es(quiebre, 4)}", texto, evidencia)
    return textos


def _plazo_texto(c: Cotizacion) -> str:
    v = c.campos["plazo_entrega"].valor()
    return f"entrega en {v.canonico()}" if v else "sin plazo de entrega"


_POR_CONFIRMAR = ("no_comparable", "sin_dato", "conflicto")


def _por_confirmar(evals: dict[str, Evaluacion], por_id: dict[str, Cotizacion]) -> list[Evaluacion]:
    """Offers whose power cannot be judged yet: the supplier has to answer first."""
    return [e for e in evals.values() if e.potencia in _POR_CONFIRMAR and por_id[e.id].posible_duplicado_de is None]


def _cumplen_sin_precio(evals: dict[str, Evaluacion], por_id: dict[str, Cotizacion]) -> list[Evaluacion]:
    return [
        e for e in evals.values()
        if e.potencia == "cumple" and e.precio is None and por_id[e.id].posible_duplicado_de is None
    ]


def _opciones(ranking: list[str], evals: dict[str, Evaluacion], por_id: dict[str, Cotizacion], sol: Solicitud) -> list[str]:
    opciones = []
    mejor = evals[ranking[0]] if ranking else None
    for i, cid in enumerate(ranking):
        e, c = evals[cid], por_id[cid]
        datos = []
        if i == 0 and len(ranking) > 1:
            empatadas = [x for x in ranking[1:] if evals[x].precio == e.precio]
            datos.append(f"mismo precio que {y(empatadas)}" if empatadas else "menor precio entre las que cumplen")
        elif i > 0:
            diferencia = e.precio - mejor.precio
            datos.append(f"mismo precio que {mejor.id}" if diferencia == 0 else f"{sol.moneda} {es(diferencia)} más cara que {mejor.id}")
        datos.append(_plazo_texto(c))
        datos.append(e.pendientes() or "datos completos")
        opciones.append(f"**Avanzar con {cid}**: cumple el requisito; " + "; ".join(datos) + ".")
    for e in _cumplen_sin_precio(evals, por_id):
        opciones.append(f"**Completar el precio de {e.id}**: cumple el requisito, pero su precio no se puede comparar ({e.precio_nota}).")
    req = sol.requisito
    for e in _por_confirmar(evals, por_id):
        c = por_id[e.id]
        si_confirma = []
        if mejor and e.precio is not None:
            if e.precio < mejor.precio:
                si_confirma.append(f"sería más barata que {mejor.id} ({sol.moneda} {es(mejor.precio - e.precio)} menos)")
            elif e.precio > mejor.precio:
                si_confirma.append(f"costaría {sol.moneda} {es(e.precio - mejor.precio)} más que {mejor.id}")
            else:
                si_confirma.append(f"costaría lo mismo que {mejor.id}")
        propio, del_mejor = plazo(c), (plazo(por_id[mejor.id]) if mejor else None)
        if entrega_antes(propio, del_mejor):
            si_confirma.append(f"entregaría antes ({propio.canonico()} contra {del_mejor.canonico()})")
        texto = f"**Esperar la respuesta de {e.id}**: hoy no se puede saber si cumple."
        if si_confirma:
            texto += f" Si confirma al menos {es(req.minimo)} {req.unidad} {req.regimen}, " + " y ".join(si_confirma) + "."
        opciones.append(texto)
    return opciones


def _sugerencia(ranking: list[str], evals: dict[str, Evaluacion], por_id: dict[str, Cotizacion], sol: Solicitud) -> str:
    por_confirmar = [e.id for e in _por_confirmar(evals, por_id)]
    if not ranking:
        partes = []
        sin_precio = _cumplen_sin_precio(evals, por_id)
        if sin_precio:
            verbo = "cumple" if len(sin_precio) == 1 else "cumplen"
            partes.append(
                f"{y([e.id for e in sin_precio])} {verbo} el requisito, pero sin un precio comparable: "
                "hay que completarlo antes de comparar."
            )
        if por_confirmar:
            partes.append(
                f"Falta la respuesta de {y(por_confirmar)} sobre la potencia: enviar las consultas y volver a "
                "correr la comparación con las respuestas."
            )
        if not partes:
            partes.append("Ninguna oferta alcanza el requisito con los datos que declara. Conviene ampliar la convocatoria.")
        return " ".join(partes) + " La decisión es de una persona."
    mejor = evals[ranking[0]]
    empatadas = [x for x in ranking[1:] if evals[x].precio == mejor.precio]
    pendiente = mejor.pendientes()
    if empatadas:
        texto = f"Entre las ofertas que hoy cumplen, {y([mejor.id] + empatadas)} tienen el mismo precio, el menor."
    else:
        texto = f"Entre las ofertas que hoy cumplen, {mejor.id} es la de menor precio"
        texto += "." if pendiente else " y tiene todos los datos requeridos."
    del_mejor = plazo(por_id[mejor.id])
    podrian_mejorar = []
    for cid in por_confirmar:
        e = evals[cid]
        mas_barata = e.precio is not None and e.precio < mejor.precio
        if mas_barata or entrega_antes(plazo(por_id[cid]), del_mejor):
            podrian_mejorar.append(cid)
    if podrian_mejorar:
        verbo = "confirma" if len(podrian_mejorar) == 1 else "confirman"
        texto += (
            f" Antes de adjudicar conviene esperar la respuesta de {y(podrian_mejorar)}: si {verbo} la potencia "
            f"requerida, podría mejorar el precio o el plazo."
        )
    if pendiente:
        texto += f" Antes de adjudicar falta resolver en {mejor.id}: {pendiente}."
    return texto + " La decisión es de una persona."
