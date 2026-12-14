"""Evaluation set for the extractors: expected value per field and document, scored exactly.

The same set measures the rule-based extractor (free, in CI) and the LLM extractor (paid,
on demand). In LLM mode it scores the model's own verified answer, not the result crossed
with the rules, and a document the model did not answer counts as failed: otherwise a
model that returns nothing would inherit the rules' score. That is how a cheaper model, or
a prompt change, earns its way in: by matching the score, not by looking right on one example.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .costos import Uso
from .extraccion import extraer_reglas
from .extraccion_llm import ErrorLLM, crear_cliente, extraer_ia
from .ingesta import ErrorDeEntrada, leer_documento
from .modelos import Campo, Documento, Registro

CAMPOS_EVALUADOS = ("proveedor", "potencia", "precio", "plazo_entrega", "garantia")


@dataclass
class ResultadoEval:
    aciertos: dict[str, int] = field(default_factory=dict)
    totales: dict[str, int] = field(default_factory=dict)
    fallas: list[str] = field(default_factory=list)
    sin_respuesta: list[str] = field(default_factory=list)  # documents the model did not answer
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


def cargar_conjunto(conjunto: Path) -> dict:
    try:
        datos = json.loads(conjunto.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ErrorDeEntrada(f"no existe el conjunto de evaluación {conjunto}") from None
    except json.JSONDecodeError as e:
        raise ErrorDeEntrada(f"{conjunto.name} no es JSON válido: {e}") from None
    if not isinstance(datos, dict) or not isinstance(datos.get("casos"), list):
        raise ErrorDeEntrada(f"{conjunto.name}: se espera un objeto con la lista \"casos\"")
    return datos


def evaluar(conjunto: Path, extractor: str = "reglas", modelo: str = "", cliente=None) -> ResultadoEval:
    datos = cargar_conjunto(conjunto)
    if extractor == "llm":
        # Same data policy as a comparison: the set itself must allow sending its documents.
        if datos.get("permitir_llm") is not True:
            raise ErrorDeEntrada(f"{conjunto.name} no autoriza enviar sus documentos a un modelo externo (\"permitir_llm\")")
        cliente = cliente or crear_cliente()
    base = conjunto.parent
    res = ResultadoEval()
    for caso in datos["casos"]:
        doc = leer_documento(base / caso["documento"], base)
        if not isinstance(doc, Documento):
            raise ErrorDeEntrada(f"no se pudo leer {caso['documento']}: {getattr(doc, 'motivo', 'archivo omitido')}")
        campos = None
        if extractor == "llm":
            try:
                campos = extraer_ia(doc, cliente, modelo, Registro(), res.uso)
            except ErrorLLM as e:
                res.sin_respuesta.append(f"{caso['documento']} ({e})")
        else:
            campos = extraer_reglas(doc)
        for nombre in CAMPOS_EVALUADOS:
            esperado = caso["esperado"][nombre]
            if isinstance(esperado, list):
                esperado = sorted(esperado)
            res.totales[nombre] = res.totales.get(nombre, 0) + 1
            if campos is None:
                res.fallas.append(f"{caso['documento']} · {nombre}: sin respuesta de la IA")
                continue
            real = obtenido(campos[nombre])
            if real == esperado:
                res.aciertos[nombre] = res.aciertos.get(nombre, 0) + 1
            else:
                res.fallas.append(f"{caso['documento']} · {nombre}: esperado {esperado!r}, obtenido {real!r}")
    return res
