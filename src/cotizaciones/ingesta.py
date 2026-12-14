"""Loads the request and the quote documents. Documents are untrusted input."""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .modelos import Documento, Rechazo, Requisito, Solicitud, TipoDeCambio
from .parseo import REGIMENES

EXTENSIONES = {".txt", ".md", ".eml"}
TAMANO_MAXIMO = 1_000_000  # bytes; a quote body is a few KB
LINEA_MAXIMA = 10_000  # characters; bounds the work of every parser on a hostile file
CAMPOS_CONOCIDOS = {"proveedor", "potencia", "precio", "plazo_entrega", "garantia", "contacto", "referencia"}
# The file name becomes the offer's id and appears in the report, the drafts, the CSV and
# the terminal. Anything outside this set is rejected rather than escaped in five places.
_NOMBRE_SEGURO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
# The requirement's unit, normalized like the parser does with the documents.
_UNIDADES_REQUISITO = {"kw": ("kW", 1), "mw": ("kW", 1000), "kva": ("kVA", 1), "mva": ("kVA", 1000)}
_MONEDA = re.compile(r"[A-Z]{3}")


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


def _requisito(req: dict) -> Requisito:
    minimo = req["minimo"]
    _decimal(minimo, "requisito_potencia.minimo")  # a string, never a JSON number
    if not re.fullmatch(r"\d+(\.\d+)?", minimo) or re.fullmatch(r"\d{1,3}\.\d{3}", minimo):
        # "1.200" is 1200 in Spanish and 1.2 as a decimal: refuse instead of guessing.
        raise ErrorDeEntrada(f"requisito_potencia.minimo: «{minimo}» debe ir sin separador de miles, con punto decimal (ej. \"1200\")")
    unidad = _UNIDADES_REQUISITO.get(str(req["unidad"]).lower())
    if unidad is None:
        raise ErrorDeEntrada(f"requisito_potencia.unidad: «{req['unidad']}» no es kW, MW, kVA ni MVA")
    regimen = str(req["regimen"]).upper()
    if regimen not in REGIMENES:
        raise ErrorDeEntrada(f"requisito_potencia.regimen: «{req['regimen']}» no es uno de {', '.join(REGIMENES)}")
    return Requisito(Decimal(minimo) * unidad[1], unidad[0], regimen)


def _moneda(valor: object, donde: str) -> str:
    if not isinstance(valor, str) or not _MONEDA.fullmatch(valor):
        raise ErrorDeEntrada(f"{donde}: «{valor}» no es un código de moneda ISO 4217 (ej. USD)")
    return valor


def cargar_solicitud(ruta: Path) -> Solicitud:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        tasas = tuple(
            TipoDeCambio(
                _moneda(t["de"], f"tipos_de_cambio[{i}].de"),
                _moneda(t["a"], f"tipos_de_cambio[{i}].a"),
                _decimal(t["tasa"], f"tipos_de_cambio[{i}].tasa"),
                str(t["fuente"]),
            )
            for i, t in enumerate(datos.get("tipos_de_cambio", []))
        )
        solicitud = Solicitud(
            id=str(datos["id"]),
            descripcion=str(datos["descripcion"]),
            requisito=_requisito(datos["requisito_potencia"]),
            moneda=_moneda(datos["moneda_comparacion"], "moneda_comparacion"),
            tipos_de_cambio=tasas,
            campos_requeridos=tuple(datos["campos_requeridos"]),
            permitir_llm=datos.get("permitir_llm", False) is True,
            nota=str(datos.get("nota", "")),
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
    # The name of a rejected file still reaches the report and the console: no control
    # characters (a terminal escape sequence in a file name is still an escape sequence).
    relativo = "".join(c if c.isprintable() else "?" for c in ruta.relative_to(base).as_posix())
    if ruta.name.startswith("."):
        return None
    if ruta.is_symlink():
        return Rechazo(relativo, "enlace simbólico: no se sigue (podría apuntar fuera de la carpeta)")
    if not ruta.is_file():
        return None
    if ruta.suffix.lower() not in EXTENSIONES:
        return Rechazo(relativo, f"extensión {Path(relativo).suffix or '(ninguna)'} no admitida; se aceptan {', '.join(sorted(EXTENSIONES))}")
    if not _NOMBRE_SEGURO.fullmatch(ruta.stem):
        return Rechazo(relativo, "el nombre del archivo solo puede tener letras sin acento, números, punto, guion y guion bajo: renombrarlo")
    tamano = ruta.stat().st_size
    if tamano > TAMANO_MAXIMO:  # checked before reading: a huge file is never loaded
        return Rechazo(relativo, f"{tamano} bytes supera el máximo de {TAMANO_MAXIMO}")
    with ruta.open("rb") as f:
        crudo = f.read(TAMANO_MAXIMO + 1)
    if len(crudo) > TAMANO_MAXIMO:
        return Rechazo(relativo, f"supera el máximo de {TAMANO_MAXIMO} bytes")
    if b"\x00" in crudo:
        return Rechazo(relativo, "contiene bytes nulos: parece un archivo binario")
    try:
        texto = crudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        return Rechazo(relativo, "no es texto UTF-8")
    lineas = texto.splitlines()
    if any(len(linea) > LINEA_MAXIMA for linea in lineas):
        return Rechazo(relativo, f"tiene una línea de más de {LINEA_MAXIMA} caracteres: no parece una cotización")
    return Documento(
        id=ruta.stem,
        archivo=relativo,
        sha256=hashlib.sha256(crudo).hexdigest(),
        texto=texto,
        lineas=tuple(lineas),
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
