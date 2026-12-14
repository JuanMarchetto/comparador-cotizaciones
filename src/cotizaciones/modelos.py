"""Data model. Every extracted value carries the exact span of the document it came from."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from .formato import plano


@dataclass(frozen=True)
class Fuente:
    """Verbatim span of a source document. Columns are 1-based and inclusive."""

    archivo: str  # path relative to the case directory, e.g. "cotizaciones/B.txt"
    linea: int
    col_inicio: int
    col_fin: int
    texto: str

    def ref(self) -> str:
        return f"{self.archivo}:{self.linea}:{self.col_inicio}-{self.col_fin}"


@dataclass(frozen=True)
class Potencia:
    valor: Decimal
    unidad: str  # "kW" (active), "kVA" (apparent) or "kWm" (engine shaft)
    regimen: str | None  # ISO 8528-1 rating: COP, PRP, LTP, ESP, DCP; None = not stated

    def canonico(self) -> str:
        return f"{plano(self.valor)} {self.unidad} {self.regimen or '?'}"


@dataclass(frozen=True)
class Dinero:
    monto: Decimal
    moneda: str  # ISO 4217 code, or "?" when the document uses an ambiguous symbol such as "$"
    impuesto: str | None = None  # "sin IVA" / "con IVA" when the document says so next to the amount

    def canonico(self) -> str:
        extra = f" {self.impuesto}" if self.impuesto else ""
        return f"{plano(self.monto)} {self.moneda}{extra}"


@dataclass(frozen=True)
class Duracion:
    cantidad: Decimal
    unidad: str  # "días" or "meses"
    calificador: str | None = None  # "hábiles", "corridos", ... when the document says so

    def canonico(self) -> str:
        extra = f" {self.calificador}" if self.calificador else ""
        return f"{plano(self.cantidad)} {self.unidad}{extra}"


@dataclass(frozen=True)
class Texto:
    valor: str

    def canonico(self) -> str:
        return self.valor


Valor = Potencia | Dinero | Duracion | Texto


@dataclass
class Mencion:
    """One place where a document states a field. `valor` is None when the field is
    mentioned without a usable value (e.g. "Garantía: según fabricante")."""

    valor: Valor | None
    fuente: Fuente
    notas: list[str] = field(default_factory=list)
    origen: str = "reglas"  # "reglas" or "ia"
    duda: str | None = None  # the text admits more than one reading: a person decides


@dataclass
class Campo:
    nombre: str
    estado: str  # "ok" | "faltante" | "conflicto" | "revisar"
    menciones: list[Mencion] = field(default_factory=list)
    notas: list[str] = field(default_factory=list)

    def valores(self) -> list[Valor]:
        """Distinct stated values, in document order."""
        vistos: dict[str, Valor] = {}
        for m in self.menciones:
            if m.valor is not None and m.valor.canonico() not in vistos:
                vistos[m.valor.canonico()] = m.valor
        return list(vistos.values())

    def valor(self) -> Valor | None:
        """The single value, or None when missing or in conflict. A 'revisar' field returns
        its value too: callers must treat it as unconfirmed (see Evaluacion.revisar)."""
        if self.estado not in ("ok", "revisar"):
            return None
        valores = self.valores()
        return valores[0] if len(valores) == 1 else None

    def fuentes(self) -> list[Fuente]:
        return [m.fuente for m in self.menciones if m.valor is not None]


@dataclass(frozen=True)
class Documento:
    id: str
    archivo: str
    sha256: str
    texto: str
    lineas: tuple[str, ...]
    tamano: int


@dataclass(frozen=True)
class Rechazo:
    archivo: str
    motivo: str


@dataclass
class Cotizacion:
    documento: Documento
    campos: dict[str, Campo] = field(default_factory=dict)
    duplicado_de: str | None = None  # exact copy (same bytes) of another document
    posible_duplicado_de: str | None = None  # same supplier and same values, different bytes
    avisos: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.documento.id


@dataclass(frozen=True)
class Requisito:
    minimo: Decimal
    unidad: str
    regimen: str


@dataclass(frozen=True)
class TipoDeCambio:
    de: str
    a: str
    tasa: Decimal
    fuente: str


@dataclass(frozen=True)
class Solicitud:
    id: str
    descripcion: str
    requisito: Requisito
    moneda: str
    tipos_de_cambio: tuple[TipoDeCambio, ...]
    campos_requeridos: tuple[str, ...]
    permitir_llm: bool
    nota: str = ""  # shown at the top of the report, e.g. that the case is fictitious

    def tasa(self, moneda: str) -> TipoDeCambio | None:
        for t in self.tipos_de_cambio:
            if t.de == moneda and t.a == self.moneda:
                return t
        return None


@dataclass
class Decision:
    n: int
    etapa: str
    regla: str
    sujeto: str
    resultado: str
    motivo: str
    evidencia: list[str] = field(default_factory=list)
    actor: str = "sistema"


class Registro:
    """Append-only log of every decision the pipeline makes, with its rule and evidence."""

    def __init__(self) -> None:
        self.decisiones: list[Decision] = []

    def agregar(
        self,
        etapa: str,
        regla: str,
        sujeto: str,
        resultado: str,
        motivo: str,
        evidencia: list[str] | None = None,
    ) -> Decision:
        d = Decision(len(self.decisiones) + 1, etapa, regla, sujeto, resultado, motivo, evidencia or [])
        self.decisiones.append(d)
        return d
