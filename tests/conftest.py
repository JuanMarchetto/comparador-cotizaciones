from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from cotizaciones.pipeline import Resultado, ejecutar

RAIZ = Path(__file__).resolve().parent.parent
CASO = RAIZ / "datos" / "caso_ficticio"
EVALS = RAIZ / "evals" / "documentos"
FECHA = "2026-12-14"  # pinned so outputs are reproducible (see `make ejemplo`)


@pytest.fixture(scope="session")
def resultado() -> Resultado:
    return ejecutar(CASO, fecha=FECHA)


@pytest.fixture
def caso_tmp(tmp_path: Path):
    """Build a throwaway case: copy the request, then add the given quote files."""

    contador = iter(range(1000))

    def crear(documentos: dict[str, str | bytes], solicitud: str | None = None) -> Path:
        carpeta = tmp_path / f"caso{next(contador)}"
        (carpeta / "cotizaciones").mkdir(parents=True)
        if solicitud is None:
            shutil.copy(CASO / "solicitud.json", carpeta / "solicitud.json")
        else:
            (carpeta / "solicitud.json").write_text(solicitud, encoding="utf-8")
        for nombre, contenido in documentos.items():
            ruta = carpeta / "cotizaciones" / nombre
            if isinstance(contenido, bytes):
                ruta.write_bytes(contenido)
            else:
                ruta.write_text(contenido, encoding="utf-8")
        return carpeta

    return crear


def texto_de(nombre: str) -> str:
    """A case or evaluation document by file name."""
    for carpeta in (CASO / "cotizaciones", EVALS):
        if (carpeta / nombre).exists():
            return (carpeta / nombre).read_text(encoding="utf-8")
    raise FileNotFoundError(nombre)
