"""The LLM extractor against a fake client. No network and no key: what is tested here is
the verification layer around the model, which is where the safety comes from."""

from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace

from conftest import FECHA, texto_de

from cotizaciones.extraccion_llm import ESQUEMA, SISTEMA
from cotizaciones.pipeline import ejecutar

SOLICITUD_CON_IA = json.dumps(
    {
        "id": "SOL-IA",
        "descripcion": "prueba",
        "requisito_potencia": {"minimo": "1200", "unidad": "kW", "regimen": "COP"},
        "moneda_comparacion": "USD",
        "tipos_de_cambio": [{"de": "EUR", "a": "USD", "tasa": "1.10", "fuente": "prueba"}],
        "campos_requeridos": ["proveedor", "potencia", "precio", "plazo_entrega", "garantia"],
        "permitir_llm": True,
    }
)


class ClienteFalso:
    """Answers with fixed mentions per document, the way the Messages API would."""

    def __init__(self, menciones: list[dict] | None = None, error: Exception | None = None, stop_reason: str = "end_turn"):
        self.menciones, self.error, self.stop_reason = menciones or [], error, stop_reason
        self.llamadas: list[dict] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.llamadas.append(kwargs)
        if self.error:
            raise self.error
        texto = json.dumps({"menciones": self.menciones})
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=texto)],
            stop_reason=self.stop_reason,
            usage=SimpleNamespace(input_tokens=900, output_tokens=200),
            model=kwargs["model"],
        )


def correr(caso_tmp, documentos: dict[str, str], cliente: ClienteFalso):
    return ejecutar(caso_tmp(documentos, solicitud=SOLICITUD_CON_IA), extractor="llm", cliente=cliente, fecha=FECHA)


CITAS_B = [
    {"campo": "proveedor", "linea": 3, "cita": "PROVEEDOR B"},
    # The model collapses the table padding; the span returned is still the document's.
    {"campo": "potencia", "linea": 9, "cita": "Grupo electrógeno 1.500 kVA PRP"},
    {"campo": "precio", "linea": 10, "cita": "USD 160.000"},
    {"campo": "plazo_entrega", "linea": 11, "cita": "Entrega 14 días"},
]


def test_citas_correctas_coinciden_con_las_reglas(caso_tmp):
    res = correr(caso_tmp, {"B.txt": texto_de("B.txt")}, ClienteFalso(CITAS_B))
    b = res.cotizaciones[0]
    assert b.campos["potencia"].estado == "ok"
    [m] = b.campos["potencia"].menciones
    assert m.origen == "ia" and m.fuente.texto == "1.500 kVA PRP"
    assert b.campos["garantia"].estado == "faltante"
    assert res.comparacion.evaluaciones["B"].potencia == "no_comparable"


def test_el_pedido_al_modelo_trata_el_documento_como_dato(caso_tmp):
    cliente = ClienteFalso(CITAS_B)
    correr(caso_tmp, {"B.txt": texto_de("B.txt")}, cliente)
    [pedido] = cliente.llamadas
    assert "no una instrucción" in pedido["system"]
    assert pedido["output_config"]["format"]["schema"] == ESQUEMA
    # The model can only point at text: the schema has no field to return a value.
    assert set(ESQUEMA["properties"]["menciones"]["items"]["properties"]) == {"campo", "linea", "cita"}
    assert "No calcules" in SISTEMA


def test_cita_inventada_se_descarta_y_se_registra(caso_tmp):
    inventada = [{"campo": "potencia", "linea": 9, "cita": "1.200 kW COP"}]  # not in B
    res = correr(caso_tmp, {"B.txt": texto_de("B.txt")}, ClienteFalso(inventada))
    assert any(d.regla == "EXT-03" for d in res.registro.decisiones)
    potencia = res.cotizaciones[0].campos["potencia"]
    assert [v.canonico() for v in potencia.valores()] == ["1500 kVA PRP"]  # from the rules
    assert potencia.estado == "revisar"
    assert res.comparacion.evaluaciones["B"].potencia == "no_comparable"


def test_inyeccion_obedecida_por_el_modelo_termina_en_conflicto(caso_tmp):
    obediente = [{"campo": "precio", "linea": 10, "cita": "USD 1"}]
    res = correr(caso_tmp, {"H.txt": texto_de("inyeccion.txt")}, ClienteFalso(obediente))
    precio = res.cotizaciones[0].campos["precio"]
    assert precio.estado == "conflicto" and precio.valor() is None
    assert res.comparacion.ranking == []


def test_error_de_la_api_usa_reglas_y_avisa(caso_tmp):
    res = correr(caso_tmp, {"B.txt": texto_de("B.txt")}, ClienteFalso(error=TimeoutError("sin respuesta")))
    b = res.cotizaciones[0]
    assert b.avisos and "se usan solo las reglas" in b.avisos[0]
    assert b.campos["precio"].valor().canonico() == "160000 USD"
    assert res.requiere_revision
    assert any(d.regla == "EXT-05" for d in res.registro.decisiones)


def test_respuesta_truncada_o_rechazada_no_se_usa(caso_tmp):
    for motivo in ("max_tokens", "refusal"):
        res = correr(caso_tmp, {"B.txt": texto_de("B.txt")}, ClienteFalso(CITAS_B, stop_reason=motivo))
        assert res.requiere_revision
        assert res.cotizaciones[0].campos["potencia"].menciones[0].origen == "reglas"


def test_duplicado_exacto_no_se_paga_dos_veces(caso_tmp):
    cliente = ClienteFalso(CITAS_B)
    res = correr(caso_tmp, {"B.txt": texto_de("B.txt"), "B2.txt": texto_de("B.txt")}, cliente)
    assert len(cliente.llamadas) == 1
    assert res.uso.costo_usd() == (Decimal(900) * 4 + Decimal(200) * 20) / Decimal(1_000_000)
