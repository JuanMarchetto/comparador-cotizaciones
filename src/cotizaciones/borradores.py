"""Supplier query drafts. They are files for a person to review; nothing here can send them."""

from __future__ import annotations

from .comparacion import NOMBRES, Comparacion, ecos_del_pedido
from .formato import es, md, plural
from .modelos import Campo, Cotizacion, Dinero, Mencion, Potencia, Registro, Solicitud

_REGIMEN = {
    "COP": "potencia continua",
    "PRP": "potencia principal",
    "LTP": "potencia por tiempo limitado",
    "ESP": "potencia de emergencia",
    "DCP": "potencia continua para centros de datos",
}


# Why a declared power in another unit cannot be turned into the requested one.
_SIN_CONVERSION = {
    "kVA": "depende del factor de potencia del equipo",
    "kW": "depende del factor de potencia del equipo",
    "kWm": "es potencia del motor y la eléctrica depende del rendimiento del alternador",
}


_ARTICULO = {"proveedor": "el", "potencia": "la", "precio": "el", "plazo_entrega": "el", "garantia": "la", "contacto": "el", "referencia": "la"}


def _citar(menciones: list[Mencion]) -> str:
    return ", ".join(f"«{md(m.fuente.texto)}»" for m in menciones)


def _citas(cot: Cotizacion, campo: str) -> str:
    return _citar(cot.campos[campo].menciones)


def _dudosas(campo: Campo) -> list[Mencion]:
    return [m for m in campo.menciones if m.duda]


def _consulta_potencia(cot: Cotizacion, estado: str, sol: Solicitud) -> str | None:
    req = sol.requisito
    campo = cot.campos["potencia"]
    pedido = (
        f"Nuestro requisito es de al menos {es(req.minimo)} {req.unidad} en régimen {req.regimen} "
        f"({_REGIMEN.get(req.regimen, req.regimen)}, ISO 8528-1). ¿Podrían indicar la potencia activa "
        f"en {req.unidad}, en régimen {req.regimen}, del equipo ofertado?"
    )
    ecos = ecos_del_pedido(campo, req, cot.documento.lineas)
    propias = [m for m in campo.menciones if isinstance(m.valor, Potencia) and m not in ecos]
    if estado == "sin_dato":
        if ecos:
            return f"La cotización menciona {_citar(ecos)} solo al referirse a lo pedido, no como potencia del equipo ofertado. {pedido}"
        return f"La cotización no indica la potencia del equipo. {pedido}"
    if estado == "conflicto":
        if _dudosas(campo):
            return f"La cotización indica {_citar(_dudosas(campo))}, que admite más de una lectura. {pedido}"
        return (
            f"La cotización menciona más de una potencia ({_citar(propias)}) y no queda claro cuál corresponde "
            f"al equipo ofertado. {pedido}"
        )
    if estado != "no_comparable":
        return None
    potencias = [m.valor for m in propias]
    texto = f"La cotización indica {_citar(propias)}. {pedido}"
    otras_unidades = sorted({p.unidad for p in potencias if p.unidad != req.unidad})
    otros_regimenes = sorted({p.regimen for p in potencias if p.regimen and p.regimen != req.regimen})
    for unidad in otras_unidades:
        razon = _SIN_CONVERSION.get(unidad, f"no es la unidad pedida ({req.unidad})")
        texto += f" No podemos calcularla a partir de los {unidad}: {razon}."
    if otros_regimenes:
        inicio = "Tampoco" if otras_unidades else "No podemos calcularla"
        texto += (
            f" {inicio} a partir de la potencia {', '.join(otros_regimenes)}: la potencia {req.regimen} "
            "la define el fabricante para cada equipo."
        )
    if any(p.regimen is None for p in potencias):
        texto += " Les pedimos también que indiquen el régimen de cada potencia declarada."
    return texto


def _consulta_campo(cot: Cotizacion, nombre: str) -> str | None:
    campo = cot.campos[nombre]
    etiqueta = NOMBRES[nombre]
    el = f"{_ARTICULO[nombre]} {etiqueta}"
    if campo.estado == "conflicto":
        if _dudosas(campo):
            return f"La cotización indica {_citar(_dudosas(campo))}, que admite más de una lectura. ¿Podrían confirmar {el}?"
        return f"La cotización indica valores distintos de {etiqueta} ({_citas(cot, nombre)}). ¿Cuál es el valor vigente?"
    if campo.estado == "revisar" and all(m.origen == "ia" for m in campo.menciones if m.valor is not None):
        # Only the model found it: the supplier confirms instead of the system assuming it.
        valor = campo.valor()
        if valor is not None:
            return f"Entendemos que {el} es {md(valor.canonico())} ({_citar([m for m in campo.menciones if m.valor])}). ¿Podrían confirmarlo?"
    if nombre == "precio":
        valor = campo.valor()
        if campo.estado == "faltante":
            if campo.menciones:
                return f"La cotización menciona importes ({_citas(cot, 'precio')}) pero no un precio total. ¿Podrían indicar el precio total y su moneda?"
            return "La cotización no indica el precio. ¿Podrían indicar el precio total y su moneda?"
        if isinstance(valor, Dinero) and valor.moneda == "?":
            return f"La cotización indica {_citas(cot, 'precio')} sin aclarar la moneda. ¿Podrían confirmarla?"
        return None
    if campo.estado != "faltante":
        return None
    if nombre == "plazo_entrega":
        if campo.menciones:
            return f"La cotización menciona la entrega ({_citas(cot, nombre)}) sin un plazo en días. ¿Podrían indicarlo?"
        return "La cotización no indica el plazo de entrega. ¿Podrían indicarlo, en días?"
    if nombre == "garantia":
        if campo.menciones:
            return f"La cotización menciona la garantía ({_citas(cot, nombre)}) sin indicar el plazo. ¿Podrían indicar el plazo y el alcance de la garantía?"
        return "La cotización no indica garantía. ¿Podrían informar el plazo y el alcance de la garantía?"
    return f"La cotización no indica {etiqueta}. ¿Podrían indicarlo?"


def generar_borradores(
    cotizaciones: list[Cotizacion], comp: Comparacion, sol: Solicitud, registro: Registro, corrida: str
) -> dict[str, str]:
    """One draft per supplier with something to ask. Returns {file name: Markdown}."""
    borradores = {}
    for cot in cotizaciones:
        if cot.duplicado_de or cot.posible_duplicado_de:
            continue
        estado_potencia = comp.evaluaciones[cot.id].potencia
        if estado_potencia == "no_cumple":
            continue  # it does not meet the requirement: there is nothing worth asking
        puntos = []
        consulta = _consulta_potencia(cot, estado_potencia, sol)
        if consulta:
            puntos.append((f"Potencia en régimen {sol.requisito.regimen}", consulta))
        for nombre in sol.campos_requeridos:
            if nombre in ("potencia", "proveedor"):
                continue
            consulta = _consulta_campo(cot, nombre)
            if consulta:
                puntos.append((NOMBRES[nombre].capitalize(), consulta))
        if not puntos:
            continue
        nombre_archivo = f"consulta_{cot.id}.md"
        borradores[nombre_archivo] = _redactar(cot, puntos, corrida)
        registro.agregar(
            "borradores",
            "BOR-01",
            cot.id,
            "borrador generado, NO enviado",
            f"{plural(len(puntos), 'consulta')}: " + "; ".join(t for t, _ in puntos),
            [f"borradores/{nombre_archivo}"],
        )
    return borradores


def _redactar(cot: Cotizacion, puntos: list[tuple[str, str]], corrida: str) -> str:
    proveedor = cot.campos["proveedor"].valor()
    contacto = cot.campos["contacto"].valor()
    referencia = cot.campos["referencia"].valor()
    # Every value here comes from the supplier's document: escaped like any other quote.
    de_quien = f"Proveedor {md(proveedor.canonico())}" if proveedor else "[proveedor: completar]"
    cotizacion = f"cotización {md(referencia.canonico())}" if referencia else "cotización"
    lineas = [
        f"# Borrador de consulta: {de_quien}",
        "",
        "> **ESTADO: BORRADOR, NO ENVIADO.**",
        "> Lo generó el sistema para que una persona lo revise, lo edite y lo envíe por el canal habitual.",
        "> Este sistema no tiene ninguna función de envío.",
        "",
        "| | |",
        "|---|---|",
        f"| Para | {md(contacto.canonico()) if contacto else '[completar]'} |",
        f"| Asunto | Consulta sobre su {cotizacion} |",
        f"| Documento de origen | `{cot.documento.archivo}` (SHA-256 `{cot.documento.sha256[:12]}…`) |",
        f"| Corrida | `{corrida}` |",
        "",
        "Texto para enviar, debajo de la línea:",
        "",
        "---",
        "",
        "Estimados:",
        "",
        f"Gracias por su {cotizacion}. Para evaluarla junto con las demás ofertas necesitamos que nos "
        "confirmen los siguientes puntos:",
        "",
    ]
    for i, (titulo, texto) in enumerate(puntos, 1):
        lineas.append(f"{i}. **{titulo}.** {texto}")
    lineas += ["", "Quedamos atentos a su respuesta.", "", "Saludos cordiales,", "", "[Nombre y cargo: completar antes de enviar]", ""]
    return "\n".join(lineas)
