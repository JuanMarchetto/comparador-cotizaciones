"""Structural guarantees, checked on the source code itself.

"The system never sends anything" is enforced by not having the code for it: no module may
import a mail or HTTP library, and only the optional LLM extractor may import the
Anthropic SDK.
"""

from __future__ import annotations

import ast
from pathlib import Path

PAQUETE = Path(__file__).resolve().parent.parent / "src" / "cotizaciones"
PROHIBIDOS = {"smtplib", "email", "imaplib", "poplib", "requests", "httpx", "httpx2", "urllib", "http", "socket", "subprocess"}


def _imports(ruta: Path) -> set[str]:
    arbol = ast.parse(ruta.read_text(encoding="utf-8"))
    nombres = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            nombres |= {a.name.split(".")[0] for a in nodo.names}
        elif isinstance(nodo, ast.ImportFrom) and nodo.level == 0 and nodo.module:
            nombres.add(nodo.module.split(".")[0])
    return nombres


def test_ningun_modulo_puede_enviar_correos_ni_hablar_http():
    for ruta in PAQUETE.glob("*.py"):
        assert not (_imports(ruta) & PROHIBIDOS), ruta.name


def test_solo_el_extractor_ia_conoce_el_sdk():
    usan_sdk = {ruta.name for ruta in PAQUETE.glob("*.py") if "anthropic" in _imports(ruta)}
    assert usan_sdk == {"extraccion_llm.py"}


def test_sin_dependencias_de_ejecucion():
    pyproject = (PAQUETE.parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    assert "dependencies = []" in pyproject
