"""LLM cost accounting, computed from the token counts the API reports for each call."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

# USD per million tokens (input, output). Anthropic list prices, checked in November 2026.
# Prices change: check them before budgeting. Claude Haiku 5.5 has a second, higher price
# card for prompts above 100K tokens; a quote is about 1K tokens. Output tokens include
# the model's thinking, which Claude Opus 5.5 does not let you turn off.
# The second group are the models a server-side fallback can answer with.
PRECIOS_USD_POR_MILLON = {
    "claude-opus-5-5": (Decimal("4"), Decimal("20")),
    "claude-sonnet-5-5": (Decimal("2"), Decimal("10")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "claude-opus-5": (Decimal("5"), Decimal("25")),
    "claude-opus-4-8": (Decimal("5"), Decimal("25")),
    "claude-sonnet-5": (Decimal("2"), Decimal("10")),
}


@dataclass
class Uso:
    llamadas: int = 0
    tokens: dict[str, list[int]] = field(default_factory=dict)  # model -> [input, output]

    def sumar(self, modelo: str, entrada: int, salida: int) -> None:
        """One call answered by one model."""
        self.llamadas += 1
        self.sumar_tokens(modelo, entrada, salida)

    def sumar_tokens(self, modelo: str, entrada: int, salida: int) -> None:
        acumulado = self.tokens.setdefault(modelo, [0, 0])
        acumulado[0] += entrada
        acumulado[1] += salida

    def costo_usd(self) -> Decimal | None:
        """None when a model has no known price: better no number than a wrong one."""
        total = Decimal(0)
        for modelo, (entrada, salida) in self.tokens.items():
            precio = PRECIOS_USD_POR_MILLON.get(modelo)
            if precio is None:
                return None
            total += (entrada * precio[0] + salida * precio[1]) / Decimal(1_000_000)
        return total
