"""Supplier query drafts. They are files for a person to review; nothing here can send them."""

from __future__ import annotations

from .comparacion import NOMBRES, Comparacion
from .formato import es, md
from .modelos import Cotizacion, Dinero, Potencia, Registro, Solicitud

_REGIMEN = {
    "COP": "potencia continua",
    "PRP": "potencia principal",
    "LTP": "potencia por tiempo limitado",
    "ESP": "potencia de emergencia",
    "DCP": "potencia continua para centros de datos",
}


def _citas(cot: Cotizacion, campo: str) -> str:
    return ", ".join(f"«{md(m.fuente.texto)}»" for m in cot.campos[campo].menciones)


def _consulta_potencia(cot: Cotizacion, estado: str, sol: Solicitud) -> str | None:
    req = sol.requisito
    pedido = (
        f"Nuestro requisito es de al menos {es(req.minimo)} {req.unidad} en régimen {req.regimen} "
        f"({_REGIMEN.get(req.regimen, req.regimen)}, ISO 8528-1). ¿Podrían indicar la potencia activa "
        f"en {req.unidad}, en régimen {req.regimen}, del equipo ofertado?"
    )
    if estado == "sin_dato":
        return f"La cotización no indica la potencia del equipo. {pedido}"
    if estado == "conflicto":
        return f"La cotización indica valores distintos de potencia ({_citas(cot, 'potencia')}). {pedido}"
    if estado != "no_comparable":
        return None
    potencias = [m.valor for m in cot.campos["potencia"].menciones if isinstance(m.valor, Potencia)]
    texto = f"La cotización indica {_citas(cot, 'potencia')}. {pedido}"
    otras_unidades = sorted({p.unidad for p in potencias if p.unidad != req.unidad})
    otros_regimenes = sorted({p.regimen for p in potencias if p.regimen and p.regimen != req.regimen})
    if otras_unidades:
        texto += f" No podemos calcularla a partir de los {', '.join(otras_unidades)}: depende del factor de potencia del equipo."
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
    if campo.estado == "conflicto":
        return f"La cotización indica valores distintos de {etiqueta} ({_citas(cot, nombre)}). ¿Cuál es el valor vigente?"
    if nombre == "precio":
        valor = campo.valor()
        if campo.estado == "faltante":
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
            f"{len(puntos)} consulta(s): " + "; ".join(t for t, _ in puntos),
            [f"borradores/{nombre_archivo}"],
        )
    return borradores


def _redactar(cot: Cotizacion, puntos: list[tuple[str, str]], corrida: str) -> str:
    proveedor = cot.campos["proveedor"].valor()
    contacto = cot.campos["contacto"].valor()
    referencia = cot.campos["referencia"].valor()
    de_quien = f"Proveedor {proveedor.canonico()}" if proveedor else "[proveedor: completar]"
    cotizacion = f"cotización {referencia.canonico()}" if referencia else "cotización"
    lineas = [
        f"# Borrador de consulta: {de_quien}",
        "",
        "> **ESTADO: BORRADOR, NO ENVIADO.**",
        "> Lo generó el sistema para que una persona lo revise, lo edite y lo envíe por el canal habitual.",
        "> Este sistema no tiene ninguna función de envío.",
        "",
        "| | |",
        "|---|---|",
        f"| Para | {contacto.canonico() if contacto else '[completar]'} |",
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
