"""Writes the run's outputs: report, structured export, decision log and drafts."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

from . import __version__
from .comparacion import NOMBRES
from .formato import codigo, es, es_tasa, md, plano, plural
from .ingesta import ErrorDeEntrada
from .modelos import Campo, Cotizacion, Dinero, Valor
from .pipeline import Resultado

_ESTADO_POTENCIA = {
    "cumple": "**Cumple**",
    "no_cumple": "**No cumple**",
    "no_comparable": "**No comparable**",
    "sin_dato": "Sin dato",
    "conflicto": "Datos en conflicto",
}
_ESTADO_CAMPO = {"faltante": "falta", "conflicto": "en conflicto", "revisar": "a verificar"}


def _sha256(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _borradores_previos(destino: Path) -> list[Path]:
    """Drafts left by a previous run that can be replaced. A draft that a person edited, or
    any other file, is not deleted: the run stops and says which file is in the way."""
    carpeta = destino / "borradores"
    if not carpeta.is_dir():
        return []
    try:
        generados = {
            b["archivo"]: b["sha256"]
            for b in json.loads((destino / "datos.json").read_text(encoding="utf-8")).get("borradores", [])
            if isinstance(b, dict)
        }
    except (FileNotFoundError, json.JSONDecodeError, AttributeError, KeyError, TypeError):
        generados = {}
    reemplazables, ajenos = [], []
    for ruta in sorted(carpeta.iterdir()):
        if ruta.is_file() and generados.get(ruta.name) == hashlib.sha256(ruta.read_bytes()).hexdigest():
            reemplazables.append(ruta)
        else:
            ajenos.append(ruta.name)
    if ajenos:
        raise ErrorDeEntrada(
            f"{carpeta} tiene archivos que no generó la corrida anterior o que se editaron después "
            f"({', '.join(ajenos)}). Para no pisarlos, moverlos o usar otra --salida."
        )
    return reemplazables


def escribir(res: Resultado, destino: Path) -> dict[str, Path]:
    viejos = _borradores_previos(destino)  # checked before writing anything
    destino.mkdir(parents=True, exist_ok=True)
    carpeta_borradores = destino / "borradores"
    carpeta_borradores.mkdir(exist_ok=True)
    for viejo in viejos:
        viejo.unlink()  # unedited drafts from a previous run: a re-run must not leave them behind
    archivos = {
        "reporte": destino / "reporte.md",
        "datos": destino / "datos.json",
        "csv": destino / "comparacion.csv",
        "decisiones": destino / "decisiones.jsonl",
    }
    # newline="\n": the same bytes on every OS, so hashes and the published sample match.
    archivos["reporte"].write_text(reporte(res), encoding="utf-8", newline="\n")
    archivos["datos"].write_text(json.dumps(exportar(res), ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    archivos["csv"].write_text(csv_comparacion(res), encoding="utf-8", newline="\n")
    archivos["decisiones"].write_text(
        "".join(json.dumps({"corrida": res.corrida, **asdict(d)}, ensure_ascii=False) + "\n" for d in res.registro.decisiones),
        encoding="utf-8",
        newline="\n",
    )
    for nombre, texto in res.borradores.items():
        ruta = carpeta_borradores / nombre
        ruta.write_text(texto, encoding="utf-8", newline="\n")
        archivos[nombre] = ruta
    return archivos


# --- Helpers ---------------------------------------------------------------------------


def _vigentes(res: Resultado) -> list[Cotizacion]:
    """Unique quotes in reading order: compliant ones by price first, then the rest."""
    orden = {cid: i for i, cid in enumerate(res.comparacion.ranking)}
    unicas = [c for c in res.cotizaciones if not c.duplicado_de]
    return sorted(unicas, key=lambda c: (orden.get(c.id, len(orden)), c.id))


def _valor_celda(campo: Campo, formato=None) -> str:
    if campo.estado in ("faltante", "conflicto"):
        return f"*{_ESTADO_CAMPO[campo.estado]}*"
    valores = campo.valores()
    texto = " / ".join(formato(v) if formato else md(v.canonico()) for v in valores)
    return texto + (" *(a verificar)*" if campo.estado == "revisar" else "")


def _potencia(v: Valor) -> str:
    return f"{es(v.valor)} {v.unidad} {v.regimen or '(sin régimen)'}"


def _dinero(v: Dinero) -> str:
    texto = f"{v.moneda if v.moneda != '?' else '$ (moneda no indicada)'} {es(v.monto)}"
    return texto + (f" ({v.impuesto})" if v.impuesto else "")


# --- Report ----------------------------------------------------------------------------


def reporte(res: Resultado) -> str:
    sol, comp = res.solicitud, res.comparacion
    req = sol.requisito
    vigentes = _vigentes(res)
    duplicados = [c for c in res.cotizaciones if c.duplicado_de]
    evals = comp.evaluaciones
    o: list[str] = []
    w = o.append

    w(f"# Comparación de cotizaciones: {md(sol.id)}")
    w("")
    if sol.nota:
        w(f"> {md(sol.nota)}")
        w("")
    w("| | |")
    w("|---|---|")
    w(f"| Solicitud | {md(sol.descripcion)} |")
    w(f"| Requisito de potencia | al menos {es(req.minimo)} {req.unidad}, régimen {req.regimen} |")
    tasas = "; ".join(f"1 {t.de} = {es_tasa(t.tasa)} {t.a} ({md(t.fuente)})" for t in sol.tipos_de_cambio) or "sin conversiones"
    w(f"| Moneda de comparación | {sol.moneda}. {tasas} |")
    w(
        f"| Documentos | {len(res.cotizaciones)} leídos, {plural(len(vigentes), 'oferta única', 'ofertas únicas')}, "
        f"{plural(len(duplicados), 'duplicado')}, {plural(len(res.rechazos), 'rechazado')} |"
    )
    if res.extractor == "reglas":
        extractor = "reglas (determinista, sin red)"
    elif res.uso.llamadas:
        extractor = f"IA ({res.modelo}) verificada contra reglas"
    else:
        extractor = f"IA ({res.modelo}) sin respuestas: se usaron solo las reglas"
    w(f"| Extractor | {extractor} |")
    w(f"| Corrida | `{res.corrida}`, {res.fecha}, versión {__version__} |")
    w("")

    # Summary ---------------------------------------------------------------------------
    w("## Resumen")
    w("")
    for c in duplicados:
        w(f"- **{c.id} es copia exacta de {c.duplicado_de}** (mismo SHA-256): se excluye de la comparación y queda registrada.")
    por_estado: dict[str, list[str]] = {}
    for c in vigentes:
        por_estado.setdefault(evals[c.id].potencia, []).append(c.id)
    if por_estado.get("cumple"):
        detalle = ", ".join(f"{cid} ({_potencia(evals[cid].potencia_usada.valor)})" for cid in por_estado["cumple"])
        w(f"- **Cumplen el requisito:** {detalle}.")
    if por_estado.get("no_cumple"):
        w(f"- **No cumplen el requisito:** {', '.join(por_estado['no_cumple'])}.")
    for cid in por_estado.get("no_comparable", []):
        declarada = " / ".join(_potencia(v) for v in res_campo(res, cid, "potencia").valores())
        w(f"- **{cid} no es comparable:** declara {declarada}. No se convierte a {req.unidad} {req.regimen}; hay que preguntarle al proveedor.")
    for estado in ("sin_dato", "conflicto"):
        for cid in por_estado.get(estado, []):
            w(f"- **{cid}: potencia {'sin dato' if estado == 'sin_dato' else 'en conflicto'}.** Hay que preguntarle al proveedor.")
    faltantes = [f"{NOMBRES[f]} de {c.id}" for c in vigentes for f in evals[c.id].faltantes]
    if faltantes:
        w(f"- **Faltan datos:** {'; '.join(faltantes)}.")
    conflictos = [f"{NOMBRES[f]} de {c.id}" for c in vigentes for f in evals[c.id].conflictos]
    if conflictos:
        w(f"- **Datos en conflicto o ambiguos (no se elige ninguno):** {'; '.join(conflictos)}.")
    a_verificar = [f"{NOMBRES[f]} de {c.id}" for c in vigentes for f in evals[c.id].revisar]
    if a_verificar:
        w(f"- **A verificar a mano (lo encontró un solo extractor):** {'; '.join(a_verificar)}.")
    posibles = [c for c in vigentes if c.posible_duplicado_de]
    for c in posibles:
        w(f"- **{c.id} parece un reenvío de {c.posible_duplicado_de}** (mismo proveedor y mismos valores): queda fuera del orden hasta confirmarlo.")
    if comp.ranking:
        orden = ", ".join(f"{cid} ({sol.moneda} {es(evals[cid].precio)})" for cid in comp.ranking)
        w(f"- **Orden por precio entre las que cumplen:** {orden}.")
    if res.borradores:
        w(f"- **Borradores de consulta, no enviados:** {', '.join(f'[{n}](borradores/{n})' for n in res.borradores)}.")
    w("")
    w(f"**Sugerencia del sistema (no vinculante):** {comp.sugerencia}")
    w("")

    # Comparison table --------------------------------------------------------------------
    w("## Cuadro comparativo")
    w("")
    w(f"| Oferta | Potencia declarada | Requisito ≥ {es(req.minimo)} {req.unidad} {req.regimen} | Precio declarado | Precio {sol.moneda} | Entrega | Garantía |")
    w("|---|---|---|---|---|---|---|")
    notas_precio = []
    for c in vigentes:
        e = evals[c.id]
        precio = f"{es(e.precio)}" if e.precio is not None else f"*{e.precio_nota}*"
        if e.precio is not None and e.precio_nota:
            notas_precio.append(f"{c.id}: {e.precio_nota}.")
            precio += f" ({len(notas_precio)})"
        oferta = c.id + (f" *(posible duplicado de {c.posible_duplicado_de})*" if c.posible_duplicado_de else "")
        w(
            f"| {oferta} | {_valor_celda(c.campos['potencia'], _potencia)} | {_ESTADO_POTENCIA[e.potencia]} "
            f"| {_valor_celda(c.campos['precio'], _dinero)} | {precio} | {_valor_celda(c.campos['plazo_entrega'])} "
            f"| {_valor_celda(c.campos['garantia'])} |"
        )
    for c in duplicados:
        w(f"| {c.id} | *duplicado de {c.duplicado_de}* | | | | | |")
    w("")
    for i, nota in enumerate(notas_precio, 1):
        w(f"({i}) {nota}  ")
    w("")
    w("Las ofertas que cumplen van primero, ordenadas por precio. El orden no es una adjudicación: "
      "plazo y garantía se muestran para que los pese una persona.")
    w("")

    # Power --------------------------------------------------------------------------------
    w("## Potencia: qué se compara y qué no")
    w("")
    w(f"Una potencia se compara con el requisito solo si está en la misma unidad ({req.unidad}) y en el mismo "
      f"régimen ({req.regimen}, ISO 8528-1). Se aceptan conversiones exactas, como MW a kW. No se convierte "
      "entre kVA y kW (hace falta el factor de potencia) ni entre regímenes (la potencia de cada régimen la "
      "fija el fabricante para cada equipo).")
    w("")
    for c in vigentes:
        e = evals[c.id]
        motivos = "; ".join(md(m) for m in e.potencia_motivos)
        w(f"- **{c.id}**: {_ESTADO_POTENCIA[e.potencia]}. {motivos}")
    w("")

    # Exchange rate ---------------------------------------------------------------------------
    if comp.sensibilidad:
        w("## Sensibilidad al tipo de cambio")
        w("")
        for texto in comp.sensibilidad:
            w(f"- {texto}")
        w("")
        w("El tipo de cambio es un supuesto del caso. Con una tasa real y fechada conviene volver a correr la comparación.")
        w("")

    # Duplicates and warnings ----------------------------------------------------------------
    w("## Duplicados y avisos")
    w("")
    hubo = False
    for c in duplicados:
        original = next(x for x in res.cotizaciones if x.id == c.duplicado_de)
        w(f"- `{c.documento.archivo}` es copia byte a byte de `{original.documento.archivo}` "
          f"(SHA-256 `{c.documento.sha256[:12]}…`). Excluida de la comparación.")
        hubo = True
    for c in vigentes:
        if c.posible_duplicado_de:
            w(f"- {c.id} tiene el mismo proveedor y los mismos valores que {c.posible_duplicado_de}, con contenido distinto. Confirmar si es un reenvío.")
            hubo = True
        for aviso in dict.fromkeys(c.avisos):
            w(f"- {c.id}: {md(aviso)}.")
            hubo = True
    for r in res.rechazos:
        w(f"- Documento rechazado {codigo(r.archivo)}: {md(r.motivo)}.")
        hubo = True
    if not hubo:
        w("- Sin duplicados ni avisos.")
    w("")

    # Missing data and queries -------------------------------------------------------------------
    w("## Faltantes y consultas al proveedor")
    w("")
    filas = []
    for c in vigentes:
        borrador = f"consulta_{c.id}.md"
        enlace = f"[{borrador}](borradores/{borrador})" if borrador in res.borradores else "-"
        e = evals[c.id]
        if e.potencia in ("no_comparable", "sin_dato", "conflicto"):
            filas.append(f"| {c.id} | potencia | {_ESTADO_POTENCIA[e.potencia].strip('*').lower()} | {enlace} |")
        for f in e.faltantes + e.conflictos + e.revisar:
            if f == "potencia" and f not in e.revisar:
                continue
            campo = c.campos[f]
            if campo.estado == "faltante":
                situacion = "se menciona sin valor" if campo.menciones else "no aparece en el documento"
            elif campo.estado == "conflicto":
                situacion = "lectura ambigua" if any(m.duda for m in campo.menciones) else "valores en conflicto"
            else:
                situacion = "a verificar: " + md("; ".join(campo.notas))
            filas.append(f"| {c.id} | {NOMBRES[f]} | {situacion} | {enlace} |")
    if filas:
        w("| Oferta | Campo | Situación | Borrador |")
        w("|---|---|---|---|")
        o.extend(filas)
    else:
        w("No falta ningún dato requerido.")
    w("")
    w("Los borradores no se envían: una persona los revisa, los edita y los envía por el canal habitual.")
    w("")

    # Options ------------------------------------------------------------------------------------
    w("## Opciones para decidir")
    w("")
    for i, opcion in enumerate(comp.opciones, 1):
        w(f"{i}. {opcion}")
    if not comp.opciones:
        w(f"No hay opciones con los datos actuales. {comp.sugerencia}")
    w("")
    if res.borradores:
        ejemplo = sorted(res.borradores)[0]
        w("La adjudicación la decide una persona. Para dejar constancia de lo que se haga con cada borrador:")
        w("")
        w("```bash")
        w(f"PYTHONPATH=src python3 -m cotizaciones revisar --salida <carpeta> --borrador {ejemplo} --decision aprobar --por \"Nombre\"")
        w("```")
    else:
        w("La adjudicación la decide una persona.")
    w("")

    # Traceability ----------------------------------------------------------------------------
    w("## Trazabilidad: cada dato con su fuente")
    w("")
    w("Ubicación: `archivo:línea:columna_inicial-columna_final`. El texto se copia tal cual del documento.")
    w("")
    w("| Oferta | Campo | Valor normalizado | Texto en la fuente | Ubicación | Notas |")
    w("|---|---|---|---|---|---|")
    for c in vigentes:
        for nombre in ("proveedor", "potencia", "precio", "plazo_entrega", "garantia"):
            campo = c.campos[nombre]
            if not campo.menciones:
                w(f"| {c.id} | {NOMBRES[nombre]} | *falta* | *no aparece en el documento* | | |")
                continue
            for m in campo.menciones:
                valor = md(m.valor.canonico()) if m.valor else "*sin valor*"
                notas = "; ".join(md(n) for n in m.notas + ([] if m is not campo.menciones[0] else campo.notas))
                origen = " (IA)" if m.origen == "ia" else ""
                w(f"| {c.id} | {NOMBRES[nombre]}{origen} | {valor} | «{md(m.fuente.texto)}» | `{m.fuente.ref()}` | {notas} |")
    w("")

    # Assumptions -------------------------------------------------------------------------------
    w("## Supuestos y límites")
    w("")
    for t in sol.tipos_de_cambio:
        w(f"- Tipo de cambio: 1 {t.de} = {es_tasa(t.tasa)} {t.a}, fuente: {md(t.fuente)}. No se consulta ninguna fuente externa.")
    w("- Precio, plazo y garantía se comparan tal como los declara cada proveedor. Si un importe dice «+ IVA» o "
      "«IVA incluido», se muestra junto al precio; el sistema no calcula impuestos ni evalúa el lugar de entrega.")
    w("- Dos plazos se comparan solo si tienen el mismo calificador (hábiles, corridos o sin indicar).")
    w("- Solo se convierte lo que es identidad matemática (MW a kW, semanas a días, años a meses) y la moneda "
      "con la tasa dada. Nunca kVA a kW ni un régimen a otro.")
    w("- Ante datos en conflicto el sistema no elige: marca el campo y lo pregunta.")
    w("")

    # Cost and log --------------------------------------------------------------------------------
    w("## Registro y costo")
    w("")
    w(f"- `decisiones.jsonl`: {len(res.registro.decisiones)} decisiones del sistema, cada una con regla, motivo y evidencia.")
    w("- `datos.json` y `comparacion.csv`: exportación de los datos extraídos y de la comparación.")
    if res.extractor == "llm":
        costo = res.uso.costo_usd()
        tokens = ", ".join(f"{m}: {t[0]} de entrada y {t[1]} de salida" for m, t in res.uso.tokens.items()) or "sin llamadas"
        precio = f"USD {plano(costo.quantize(Decimal('0.0001')))}" if costo is not None else "sin precio conocido para el modelo"
        w(f"- IA: {plural(res.uso.llamadas, 'llamada')}; tokens {tokens}; costo {precio}.")
    else:
        w("- Costo de esta corrida: USD 0. El extractor por reglas no llama a ningún servicio externo.")
    w("")
    return "\n".join(o)


def res_campo(res: Resultado, cid: str, nombre: str) -> Campo:
    return next(c for c in res.cotizaciones if c.id == cid).campos[nombre]


# --- Exports ---------------------------------------------------------------------------------


def _valor_json(v: Valor | None) -> dict | None:
    if v is None:
        return None
    datos = {"tipo": type(v).__name__.lower(), "canonico": v.canonico()}
    datos.update({k: plano(x) if isinstance(x, Decimal) else x for k, x in vars(v).items()})
    return datos


def _campo_json(campo: Campo) -> dict:
    valor = campo.valor()
    return {
        "estado": campo.estado,
        "valor": _valor_json(valor),
        "notas": campo.notas,
        "menciones": [
            {
                "valor": _valor_json(m.valor),
                "fuente": {**asdict(m.fuente), "ref": m.fuente.ref()},
                "notas": m.notas,
                "origen": m.origen,
            }
            for m in campo.menciones
        ],
    }


def exportar(res: Resultado) -> dict:
    sol, comp = res.solicitud, res.comparacion
    cotizaciones = {}
    for c in res.cotizaciones:
        if c.duplicado_de:
            continue
        e = comp.evaluaciones[c.id]
        cotizaciones[c.id] = {
            "campos": {n: _campo_json(campo) for n, campo in c.campos.items()},
            "evaluacion": {
                "potencia": e.potencia,
                "potencia_motivos": e.potencia_motivos,
                "precio_comparable": plano(e.precio) if e.precio is not None else None,
                "precio_nota": e.precio_nota,
                "faltantes": e.faltantes,
                "conflictos": e.conflictos,
                "revisar": e.revisar,
            },
            "posible_duplicado_de": c.posible_duplicado_de,
            "avisos": c.avisos,
        }
    return {
        "corrida": res.corrida,
        "fecha": res.fecha,
        "version": __version__,
        "extractor": res.extractor,
        "modelo": res.modelo,
        "solicitud": {
            "id": sol.id,
            "descripcion": sol.descripcion,
            "requisito_potencia": {"minimo": plano(sol.requisito.minimo), "unidad": sol.requisito.unidad, "regimen": sol.requisito.regimen},
            "moneda_comparacion": sol.moneda,
            "tipos_de_cambio": [{"de": t.de, "a": t.a, "tasa": plano(t.tasa), "fuente": t.fuente} for t in sol.tipos_de_cambio],
            "campos_requeridos": list(sol.campos_requeridos),
        },
        "documentos": [
            {"id": c.id, "archivo": c.documento.archivo, "sha256": c.documento.sha256, "bytes": c.documento.tamano, "duplicado_de": c.duplicado_de}
            for c in res.cotizaciones
        ],
        "rechazos": [asdict(r) for r in res.rechazos],
        "cotizaciones": cotizaciones,
        "ranking": comp.ranking,
        "sensibilidad_tipo_de_cambio": comp.sensibilidad,
        "opciones": comp.opciones,
        "sugerencia": comp.sugerencia,
        "borradores": [{"archivo": n, "sha256": _sha256(res.borradores[n])} for n in sorted(res.borradores)],
        "uso_llm": (
            {"llamadas": res.uso.llamadas, "tokens": res.uso.tokens, "costo_usd": plano(c) if (c := res.uso.costo_usd()) is not None else None}
            if res.extractor == "llm"
            else None
        ),
    }


class _CsvSeguro:
    """A spreadsheet runs a cell that starts with = + - @ as a formula. Text that comes from
    a document is prefixed with an apostrophe so it stays text."""

    def __init__(self, escritor) -> None:
        self.escritor = escritor

    def writerow(self, fila: list[str]) -> None:
        self.escritor.writerow(["'" + c if c[:1] in ("=", "+", "-", "@", "\t", "\r") else c for c in map(str, fila)])


def csv_comparacion(res: Resultado) -> str:
    sol, comp = res.solicitud, res.comparacion
    buf = io.StringIO()
    escritor = _CsvSeguro(csv.writer(buf, lineterminator="\n"))
    escritor.writerow([
        "oferta", "archivo", "duplicado_de", "proveedor", "potencia_declarada", "requisito",
        "precio_declarado", f"precio_{sol.moneda.lower()}", "plazo_entrega", "garantia", "faltantes",
        "fuente_potencia", "fuente_precio",
    ])

    def texto(campo: Campo) -> str:
        if campo.estado in ("faltante", "conflicto"):
            return campo.estado
        return " / ".join(v.canonico() for v in campo.valores())

    for c in res.cotizaciones:
        if c.duplicado_de:
            escritor.writerow([c.id, c.documento.archivo, c.duplicado_de] + [""] * 10)
            continue
        e = comp.evaluaciones[c.id]
        escritor.writerow([
            c.id, c.documento.archivo, "", texto(c.campos["proveedor"]), texto(c.campos["potencia"]), e.potencia,
            texto(c.campos["precio"]), plano(e.precio) if e.precio is not None else "",
            texto(c.campos["plazo_entrega"]), texto(c.campos["garantia"]), " ".join(e.faltantes),
            " ".join(f.ref() for f in c.campos["potencia"].fuentes()),
            " ".join(f.ref() for f in c.campos["precio"].fuentes()),
        ])
    return buf.getvalue()
