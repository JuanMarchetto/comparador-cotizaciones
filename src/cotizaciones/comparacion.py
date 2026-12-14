"""Duplicates, completeness and comparison against the request.

The rule that matters most lives in `evaluar_potencia`: a declared power is compared only
when it has the same unit and the same rating as the requirement. Nothing is converted
between kVA and kW, or between ratings (PRP, COP, ...), because that needs data the quote
does not state (power factor, the manufacturer's rating curve).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from .formato import es, redondear_dinero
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
    revisar: list[str] = field(default_factory=list)

    def plazo_dias(self, cot: Cotizacion) -> Decimal | None:
        v = cot.campos["plazo_entrega"].valor()
        return v.cantidad if isinstance(v, Duracion) and v.unidad == "días" else None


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


def evaluar_potencia(campo: Campo, req: Requisito) -> tuple[str, list[str], Mencion | None]:
    if campo.estado == "faltante":
        return "sin_dato", ["el documento no declara potencia"], None
    if campo.estado == "conflicto":
        return "conflicto", list(campo.notas), None
    menciones = [m for m in campo.menciones if isinstance(m.valor, Potencia)]
    iguales = [m for m in menciones if m.valor.unidad == req.unidad and m.valor.regimen == req.regimen]
    if iguales:
        m = iguales[0]
        cumple = m.valor.valor >= req.minimo
        signo = "≥" if cumple else "<"
        texto = f"{es(m.valor.valor)} {req.unidad} {req.regimen} {signo} {es(req.minimo)} {req.unidad} {req.regimen}"
        return ("cumple" if cumple else "no_cumple"), [texto], m
    motivos = []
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


def comparar(cotizaciones: list[Cotizacion], sol: Solicitud, registro: Registro) -> Comparacion:
    vigentes = [c for c in cotizaciones if c.duplicado_de is None]
    por_id = {c.id: c for c in vigentes}
    evaluaciones: dict[str, Evaluacion] = {}

    for c in vigentes:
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

        e.potencia, e.potencia_motivos, e.potencia_usada = evaluar_potencia(c.campos["potencia"], sol.requisito)
        regla = {"cumple": "CMP-01", "no_cumple": "CMP-02", "no_comparable": "CMP-03", "sin_dato": "CMP-04", "conflicto": "CMP-04"}[e.potencia]
        evidencia = [m.fuente.ref() for m in c.campos["potencia"].menciones]
        registro.agregar("comparación", regla, c.id, e.potencia.replace("_", " "), " | ".join(e.potencia_motivos), evidencia)

        _evaluar_precio(c, e, sol, registro)
        evaluaciones[c.id] = e

    candidatas = [
        e for e in evaluaciones.values()
        if e.potencia == "cumple" and e.precio is not None and por_id[e.id].posible_duplicado_de is None
    ]
    candidatas.sort(key=lambda e: (e.precio, e.plazo_dias(por_id[e.id]) or Decimal("Infinity"), e.id))
    ranking = [e.id for e in candidatas]
    registro.agregar(
        "comparación",
        "ORD-01",
        "comparación",
        " < ".join(ranking) if ranking else "ninguna oferta cumple con precio comparable",
        f"orden por precio en {sol.moneda} (desempate: plazo de entrega) solo entre las ofertas que cumplen; no es una adjudicación",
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
    e.precio_nota = f"{v.moneda} {es(v.monto)} × {es(tasa.tasa, 2)} = {sol.moneda} {es(e.precio)}"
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
            par = f"1 {original.moneda} = {es(tasa.tasa, 2)} {sol.moneda}"
            if diferencia > 0:
                texto = (
                    f"Con {par}, {ext.id} cuesta {sol.moneda} {es(diferencia)} más que {local.id}. "
                    f"{ext.id} pasaría a ser más barata si 1 {original.moneda} < {es(quiebre, 4)} {sol.moneda}."
                )
            else:
                texto = (
                    f"Con {par}, {ext.id} cuesta {sol.moneda} {es(-diferencia)} menos que {local.id}. "
                    f"Dejaría de serlo si 1 {original.moneda} > {es(quiebre, 4)} {sol.moneda}."
                )
            textos.append(texto)
            evidencia = [f.ref() for cid in (ext.id, local.id) for f in por_id[cid].campos["precio"].fuentes()]
            registro.agregar("comparación", "ORD-02", f"{ext.id} vs {local.id}", f"quiebre en {es(quiebre, 4)}", texto, evidencia)
    return textos


def _plazo_texto(c: Cotizacion) -> str:
    v = c.campos["plazo_entrega"].valor()
    return f"entrega en {v.canonico()}" if v else "sin plazo de entrega"


def _opciones(ranking: list[str], evals: dict[str, Evaluacion], por_id: dict[str, Cotizacion], sol: Solicitud) -> list[str]:
    opciones = []
    mejor = evals[ranking[0]] if ranking else None
    for i, cid in enumerate(ranking):
        e, c = evals[cid], por_id[cid]
        datos = []
        if i == 0 and len(ranking) > 1:
            datos.append("menor precio entre las que cumplen")
        elif i > 0:
            datos.append(f"{sol.moneda} {es(e.precio - mejor.precio)} más cara que {mejor.id}")
        datos.append(_plazo_texto(c))
        datos.append("falta " + ", ".join(NOMBRES[f] for f in e.faltantes) if e.faltantes else "datos completos")
        opciones.append(f"**Avanzar con {cid}**: cumple el requisito; " + "; ".join(datos) + ".")
    for e in evals.values():
        if e.potencia == "cumple" and e.precio is None and por_id[e.id].posible_duplicado_de is None:
            opciones.append(f"**Completar el precio de {e.id}**: cumple el requisito, pero su precio no se puede comparar ({e.precio_nota}).")
    pendientes = [
        e for e in evals.values()
        if e.potencia in ("no_comparable", "sin_dato", "conflicto") and por_id[e.id].posible_duplicado_de is None
    ]
    req = sol.requisito
    for e in pendientes:
        c = por_id[e.id]
        si_confirma = []
        if mejor and e.precio is not None:
            if e.precio < mejor.precio:
                si_confirma.append(f"sería la más barata ({sol.moneda} {es(mejor.precio - e.precio)} menos que {mejor.id})")
            else:
                si_confirma.append(f"costaría {sol.moneda} {es(e.precio - mejor.precio)} más que {mejor.id}")
        dias, dias_mejor = e.plazo_dias(c), (mejor.plazo_dias(por_id[mejor.id]) if mejor else None)
        if dias is not None and dias_mejor is not None and dias < dias_mejor:
            si_confirma.append(f"entregaría antes ({es(dias)} días contra {es(dias_mejor)})")
        texto = f"**Esperar la respuesta de {e.id}**: hoy no se puede saber si cumple."
        if si_confirma:
            texto += f" Si confirma al menos {es(req.minimo)} {req.unidad} {req.regimen}, " + " y ".join(si_confirma) + "."
        opciones.append(texto)
    return opciones


def _sugerencia(ranking: list[str], evals: dict[str, Evaluacion], por_id: dict[str, Cotizacion], sol: Solicitud) -> str:
    if not ranking:
        return (
            "Ninguna oferta cumple hoy el requisito con datos verificables. Enviar las consultas "
            "y volver a correr la comparación con las respuestas. La decisión es de una persona."
        )
    mejor = evals[ranking[0]]
    texto = f"Entre las ofertas que hoy cumplen, {mejor.id} es la de menor precio"
    texto += " y tiene todos los datos requeridos." if not mejor.faltantes else "."
    dias_mejor = mejor.plazo_dias(por_id[mejor.id])
    podrian_mejorar = []
    for e in evals.values():
        if e.potencia not in ("no_comparable", "sin_dato", "conflicto") or por_id[e.id].posible_duplicado_de:
            continue
        dias = e.plazo_dias(por_id[e.id])
        mas_barata = e.precio is not None and e.precio < mejor.precio
        mas_rapida = dias is not None and dias_mejor is not None and dias < dias_mejor
        if mas_barata or mas_rapida:
            podrian_mejorar.append(e.id)
    if podrian_mejorar:
        quienes = ", ".join(podrian_mejorar)
        verbo = "confirma" if len(podrian_mejorar) == 1 else "confirman"
        texto += (
            f" Antes de adjudicar conviene esperar la respuesta de {quienes}: si {verbo} la potencia "
            f"requerida, podría mejorar el precio o el plazo."
        )
    if mejor.faltantes:
        texto += f" Antes de adjudicar falta confirmar {', '.join(NOMBRES[f] for f in mejor.faltantes)} de {mejor.id}."
    return texto + " La decisión es de una persona."
