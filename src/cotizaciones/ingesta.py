"""Loads the request and the quote documents. Documents are untrusted input."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .modelos import Documento, Rechazo, Requisito, Solicitud, TipoDeCambio

EXTENSIONES = {".txt", ".md", ".eml"}
TAMANO_MAXIMO = 1_000_000  # bytes; a quote body is a few KB
CAMPOS_CONOCIDOS = {"proveedor", "potencia", "precio", "plazo_entrega", "garantia", "contacto", "referencia"}


class ErrorDeEntrada(Exception):
    """Invalid case directory or request file. The run stops before touching any output."""


def _decimal(valor: object, donde: str) -> Decimal:
    # Amounts are written as strings in JSON so they never pass through float.
    if not isinstance(valor, str):
        raise ErrorDeEntrada(f"{donde}: escribí el número como texto (ej. \"1.10\"), no como {type(valor).__name__}")
    try:
        return Decimal(valor)
    except InvalidOperation:
        raise ErrorDeEntrada(f"{donde}: «{valor}» no es un número") from None


def cargar_solicitud(ruta: Path) -> Solicitud:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        req = datos["requisito_potencia"]
        tasas = tuple(
            TipoDeCambio(t["de"], t["a"], _decimal(t["tasa"], f"tipos_de_cambio[{i}].tasa"), t["fuente"])
            for i, t in enumerate(datos.get("tipos_de_cambio", []))
        )
        solicitud = Solicitud(
            id=str(datos["id"]),
            descripcion=str(datos["descripcion"]),
            requisito=Requisito(_decimal(req["minimo"], "requisito_potencia.minimo"), req["unidad"], req["regimen"]),
            moneda=datos["moneda_comparacion"],
            tipos_de_cambio=tasas,
            campos_requeridos=tuple(datos["campos_requeridos"]),
            permitir_llm=datos.get("permitir_llm", False) is True,
        )
    except FileNotFoundError:
        raise ErrorDeEntrada(f"no existe {ruta}") from None
    except json.JSONDecodeError as e:
        raise ErrorDeEntrada(f"{ruta.name} no es JSON válido: {e}") from None
    except (KeyError, TypeError) as e:
        raise ErrorDeEntrada(f"{ruta.name}: falta o es inválido el campo {e}") from None
    desconocidos = set(solicitud.campos_requeridos) - CAMPOS_CONOCIDOS
    if desconocidos:
        raise ErrorDeEntrada(f"campos_requeridos desconocidos: {', '.join(sorted(desconocidos))}")
    for t in solicitud.tipos_de_cambio:
        if t.tasa <= 0:
            raise ErrorDeEntrada(f"tipo de cambio {t.de}->{t.a} debe ser positivo")
    return solicitud


def leer_documento(ruta: Path, base: Path) -> Documento | Rechazo | None:
    """Read one file as untrusted input. None means silently skipped (hidden file, folder)."""
    relativo = ruta.relative_to(base).as_posix()
    if ruta.name.startswith("."):
        return None
    if ruta.is_symlink():
        return Rechazo(relativo, "enlace simbólico: no se sigue (podría apuntar fuera de la carpeta)")
    if not ruta.is_file():
        return None
    if ruta.suffix.lower() not in EXTENSIONES:
        return Rechazo(relativo, f"extensión {ruta.suffix or '(ninguna)'} no admitida; se aceptan {', '.join(sorted(EXTENSIONES))}")
    crudo = ruta.read_bytes()
    if len(crudo) > TAMANO_MAXIMO:
        return Rechazo(relativo, f"{len(crudo)} bytes supera el máximo de {TAMANO_MAXIMO}")
    if b"\x00" in crudo:
        return Rechazo(relativo, "contiene bytes nulos: parece un archivo binario")
    try:
        texto = crudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        return Rechazo(relativo, "no es texto UTF-8")
    return Documento(
        id=ruta.stem,
        archivo=relativo,
        sha256=hashlib.sha256(crudo).hexdigest(),
        texto=texto,
        lineas=tuple(texto.splitlines()),
        tamano=len(crudo),
    )


def cargar_documentos(directorio: Path, base: Path) -> tuple[list[Documento], list[Rechazo]]:
    """Read every quote file. A bad file is rejected and reported; it never stops the batch."""
    if not directorio.is_dir():
        raise ErrorDeEntrada(f"no existe la carpeta de cotizaciones {directorio}")
    documentos, rechazos = [], []
    for ruta in sorted(directorio.iterdir(), key=lambda p: p.name):
        leido = leer_documento(ruta, base)
        if isinstance(leido, Documento):
            documentos.append(leido)
        elif isinstance(leido, Rechazo):
            rechazos.append(leido)
    ids = [d.id for d in documentos]
    repetidos = {i for i in ids if ids.count(i) > 1}
    if repetidos:
        # Same stem with different extensions: fall back to the full file name as id.
        documentos = [
            Documento(Path(d.archivo).name, d.archivo, d.sha256, d.texto, d.lineas, d.tamano) if d.id in repetidos else d
            for d in documentos
        ]
    return documentos, rechazos
