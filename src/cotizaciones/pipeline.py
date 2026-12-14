"""The whole run: load, deduplicate, extract, compare, draft. No network unless extractor="llm"."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .borradores import generar_borradores
from .comparacion import NOMBRES, Comparacion, comparar, marcar_duplicados_exactos, marcar_duplicados_probables
from .costos import Uso
from .extraccion import extraer_reglas
from .extraccion_llm import MODELO_POR_DEFECTO, crear_cliente, extraer_llm
from .ingesta import ErrorDeEntrada, cargar_documentos, cargar_solicitud
from .modelos import Cotizacion, Rechazo, Registro, Solicitud


@dataclass
class Resultado:
    solicitud: Solicitud
    cotizaciones: list[Cotizacion]
    rechazos: list[Rechazo]
    comparacion: Comparacion
    borradores: dict[str, str]
    registro: Registro
    corrida: str
    fecha: str
    extractor: str
    modelo: str | None
    uso: Uso = field(default_factory=Uso)

    @property
    def requiere_revision(self) -> bool:
        """True when some document could not be processed normally, or when a required value
        was found by only one extractor (LLM mode). Missing data alone is a finding, not this."""
        return (
            bool(self.rechazos)
            or any(c.avisos for c in self.cotizaciones)
            or any(e.revisar for e in self.comparacion.evaluaciones.values())
        )


def fecha_de_corrida() -> str:
    """UTC date of the run. SOURCE_DATE_EPOCH (the reproducible-builds convention) pins it,
    which keeps the committed sample output byte-for-byte reproducible."""
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    momento = datetime.fromtimestamp(int(epoch), timezone.utc) if epoch else datetime.now(timezone.utc)
    return momento.date().isoformat()


def ejecutar(
    caso: Path,
    extractor: str = "reglas",
    modelo: str = MODELO_POR_DEFECTO,
    cliente=None,
    fecha: str | None = None,
) -> Resultado:
    ruta_solicitud = caso / "solicitud.json"
    sol = cargar_solicitud(ruta_solicitud)
    documentos, rechazos = cargar_documentos(caso / "cotizaciones", caso)
    if not documentos:
        raise ErrorDeEntrada(f"no hay cotizaciones legibles en {caso / 'cotizaciones'}")
    if extractor == "llm":
        if not sol.permitir_llm:
            raise ErrorDeEntrada(
                "la solicitud no autoriza enviar estos documentos a un modelo externo "
                "(\"permitir_llm\": false en solicitud.json). Es una decisión de política de datos, no técnica."
            )
        cliente = cliente or crear_cliente()

    huella = hashlib.sha256()
    huella.update(f"{__version__}|{extractor}|{modelo if extractor == 'llm' else ''}|".encode())
    huella.update(ruta_solicitud.read_bytes())
    for d in documentos:
        huella.update(f"|{d.archivo}:{d.sha256}".encode())
    corrida = huella.hexdigest()[:12]

    registro = Registro()
    for d in documentos:
        registro.agregar("ingesta", "ING-01", d.id, "leído", f"{d.archivo} · {d.tamano} bytes · SHA-256 {d.sha256[:12]}…", [d.archivo])
    for r in rechazos:
        registro.agregar("ingesta", "ING-02", r.archivo, "rechazado", r.motivo, [r.archivo])

    cotizaciones = [Cotizacion(d) for d in documentos]
    marcar_duplicados_exactos(cotizaciones, registro)

    uso = Uso()
    for c in cotizaciones:
        if c.duplicado_de:
            continue  # an exact copy is not extracted again (nor paid for, with the LLM)
        if extractor == "llm":
            c.campos, avisos = extraer_llm(c.documento, cliente, modelo, registro, uso)
            c.avisos.extend(avisos)
        else:
            c.campos = extraer_reglas(c.documento)
        for nombre in sol.campos_requeridos:
            campo = c.campos[nombre]
            valores = campo.valores()
            if not valores or campo.estado == "conflicto":
                continue  # logged in the completeness stage
            notas = [n for m in campo.menciones for n in m.notas] + campo.notas
            registro.agregar(
                "extracción",
                "EXT-01",
                c.id,
                f"{NOMBRES[nombre]} = {' / '.join(v.canonico() for v in valores)}",
                "; ".join(dict.fromkeys(notas)) or "lectura directa",
                [f.ref() for f in campo.fuentes()],
            )

    marcar_duplicados_probables([c for c in cotizaciones if not c.duplicado_de], registro)
    comp = comparar(cotizaciones, sol, registro)
    borradores = generar_borradores(cotizaciones, comp, sol, registro, corrida)
    return Resultado(
        solicitud=sol,
        cotizaciones=cotizaciones,
        rechazos=rechazos,
        comparacion=comp,
        borradores=borradores,
        registro=registro,
        corrida=corrida,
        fecha=fecha or fecha_de_corrida(),
        extractor=extractor,
        modelo=modelo if extractor == "llm" else None,
        uso=uso,
    )
