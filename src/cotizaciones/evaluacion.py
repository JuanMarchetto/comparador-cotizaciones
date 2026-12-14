"""Evaluation set for the extractors: expected value per field and document, scored exactly.

The same set measures the rule-based extractor (free, in CI) and the LLM extractor (paid,
on demand). It is how a cheaper model, or a prompt change, earns its way in: by matching
the score, not by looking right on one example.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .costos import Uso
from .extraccion import extraer_reglas
from .extraccion_llm import crear_cliente, extraer_llm
from .ingesta import ErrorDeEntrada, leer_documento
from .modelos import Campo, Documento, Registro

CAMPOS_EVALUADOS = ("proveedor", "potencia", "precio", "plazo_entrega", "garantia")


@dataclass
class ResultadoEval:
    aciertos: dict[str, int] = field(default_factory=dict)
    totales: dict[str, int] = field(default_factory=dict)
    fallas: list[str] = field(default_factory=list)
    uso: Uso = field(default_factory=Uso)

    @property
    def perfecto(self) -> bool:
        return not self.fallas


def obtenido(campo: Campo) -> object:
    """The comparable form of an extracted field: what the evaluation set writes down."""
    if campo.estado == "conflicto":
        return "CONFLICTO"
    valores = sorted(v.canonico() for v in campo.valores())
    if not valores:
        return None
    return valores if campo.nombre == "potencia" else valores[0]


def evaluar(conjunto: Path, extractor: str = "reglas", modelo: str = "", cliente=None) -> ResultadoEval:
    try:
        casos = json.loads(conjunto.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ErrorDeEntrada(f"no existe el conjunto de evaluación {conjunto}") from None
    if extractor == "llm":
        cliente = cliente or crear_cliente()
    base = conjunto.parent
    res = ResultadoEval()
    for caso in casos:
        doc = leer_documento(base / caso["documento"], base)
        if not isinstance(doc, Documento):
            raise ErrorDeEntrada(f"no se pudo leer {caso['documento']}: {getattr(doc, 'motivo', 'archivo omitido')}")
        if extractor == "llm":
            campos, _ = extraer_llm(doc, cliente, modelo, Registro(), res.uso)
        else:
            campos = extraer_reglas(doc)
        for nombre in CAMPOS_EVALUADOS:
            esperado = caso["esperado"][nombre]
            if isinstance(esperado, list):
                esperado = sorted(esperado)
            real = obtenido(campos[nombre])
            res.totales[nombre] = res.totales.get(nombre, 0) + 1
            if real == esperado:
                res.aciertos[nombre] = res.aciertos.get(nombre, 0) + 1
            else:
                res.fallas.append(f"{caso['documento']} · {nombre}: esperado {esperado!r}, obtenido {real!r}")
    return res
