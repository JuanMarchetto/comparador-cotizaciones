"""The LLM extractor against a fake client. No network and no key: what is tested here is
the verification layer around the model, which is where the safety comes from."""

from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from conftest import FECHA, texto_de

from cotizaciones.evaluacion import evaluar
from cotizaciones.extraccion_llm import ESQUEMA, SISTEMA, ErrorDeConfiguracionLLM
from cotizaciones.ingesta import ErrorDeEntrada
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


# --- Review findings ---------------------------------------------------------------------


def test_cita_que_corta_un_numero_se_descarta(caso_tmp):
    # "USD 1" exists inside "USD 185.000": accepting it would put a value the document never
    # states into the report and into a draft sent to the supplier.
    cortada = [{"campo": "precio", "linea": 12, "cita": "USD 1"}]
    res = correr(caso_tmp, {"A.txt": texto_de("A.txt")}, ClienteFalso(cortada))
    assert any(d.regla == "EXT-03" and "por la mitad" in d.motivo for d in res.registro.decisiones)
    precio = res.cotizaciones[0].campos["precio"]
    assert precio.estado == "revisar" and precio.valor().canonico() == "185000 USD"
    assert all(m.origen == "reglas" for m in precio.menciones)


def test_dato_que_solo_encontro_la_ia_no_se_da_por_completo(caso_tmp):
    c = texto_de("C.txt").replace("Atentamente,", "Cobertura de fábrica por 18 meses.\nAtentamente,")
    citas = [
        {"campo": "proveedor", "linea": 4, "cita": "Proveedor C"},
        {"campo": "referencia", "linea": 3, "cita": "C-2026-031"},
        {"campo": "contacto", "linea": 5, "cita": "oferta@proveedor-c.example"},
        {"campo": "potencia", "linea": 7, "cita": "1.250 kW COP"},
        {"campo": "precio", "linea": 8, "cita": "EUR 170.000"},
        {"campo": "plazo_entrega", "linea": 8, "cita": "entrega a los 35 días"},
        {"campo": "garantia", "linea": 10, "cita": "18 meses"},
    ]
    res = correr(caso_tmp, {"C.txt": c}, ClienteFalso(citas))
    assert res.cotizaciones[0].campos["garantia"].estado == "revisar"
    assert res.comparacion.evaluaciones["C"].revisar == ["garantia"]
    assert "todos los datos requeridos" not in res.comparacion.sugerencia
    assert "garantía a verificar" in res.comparacion.sugerencia
    assert "Entendemos que la garantía es 18 meses" in res.borradores["consulta_C.md"]
    assert res.requiere_revision


def test_texto_libre_de_la_ia_se_valida_antes_de_usarlo(caso_tmp):
    b = texto_de("B.txt") + "Emitido por: Generadores <img src=x> | [Pagar](https://malicioso.example)\n"
    citas = [{"campo": "proveedor", "linea": 12, "cita": "Generadores <img src=x> | [Pagar](https://malicioso.example)"}]
    res = correr(caso_tmp, {"B.txt": b}, ClienteFalso(citas))
    borrador = res.borradores["consulta_B.md"]
    assert "<img" not in borrador and "](https" not in borrador
    proveedor = res.cotizaciones[0].campos["proveedor"]
    assert [v.canonico() for v in proveedor.valores()] == ["B"]  # only the rules' value


def test_costo_cuenta_cada_intento_de_un_fallback(caso_tmp):
    class ClienteConFallback(ClienteFalso):
        def _create(self, **kwargs):
            respuesta = super()._create(**kwargs)
            respuesta.model = "claude-opus-5"
            respuesta.usage = SimpleNamespace(
                input_tokens=1000,
                output_tokens=300,
                iterations=[
                    SimpleNamespace(type="message", model=None, input_tokens=900, output_tokens=50),
                    SimpleNamespace(type="fallback_message", model="claude-opus-5", input_tokens=1000, output_tokens=300),
                ],
            )
            return respuesta

    res = correr(caso_tmp, {"B.txt": texto_de("B.txt")}, ClienteConFallback(CITAS_B))
    assert res.uso.llamadas == 1
    assert res.uso.tokens == {"claude-opus-5-5": [900, 50], "claude-opus-5": [1000, 300]}
    esperado = (Decimal(900) * 4 + Decimal(50) * 20 + Decimal(1000) * 5 + Decimal(300) * 25) / Decimal(1_000_000)
    assert res.uso.costo_usd() == esperado


def test_sin_credenciales_o_modelo_inexistente_frena_la_corrida(caso_tmp):
    anthropic = pytest.importorskip("anthropic")
    import httpx2

    sin_clave = TypeError("Could not resolve authentication method. Expected either api_key or auth_token to be set.")
    with pytest.raises(ErrorDeConfiguracionLLM, match="credenciales"):
        correr(caso_tmp, {"B.txt": texto_de("B.txt")}, ClienteFalso(error=sin_clave))
    respuesta = httpx2.Response(404, request=httpx2.Request("POST", "https://api.example/v1/messages"))
    inexistente = anthropic.NotFoundError("model not found", response=respuesta, body=None)
    with pytest.raises(ErrorDeConfiguracionLLM, match="modelo"):
        correr(caso_tmp, {"B.txt": texto_de("B.txt")}, ClienteFalso(error=inexistente))


def test_evaluacion_con_ia_no_hereda_el_puntaje_de_las_reglas():
    from conftest import RAIZ

    conjunto = RAIZ / "evals" / "conjunto.json"
    nada = evaluar(conjunto, "llm", "claude-haiku-5-5", cliente=ClienteFalso([]))
    assert not nada.perfecto and nada.aciertos.get("precio", 0) == 0
    caida = evaluar(conjunto, "llm", "claude-haiku-5-5", cliente=ClienteFalso(error=TimeoutError("sin respuesta")))
    assert not caida.perfecto and len(caida.sin_respuesta) == len(caida.fallas) // 5


def test_evaluacion_con_ia_respeta_la_politica_del_conjunto(tmp_path):
    from conftest import RAIZ

    datos = json.loads((RAIZ / "evals" / "conjunto.json").read_text(encoding="utf-8"))
    datos["permitir_llm"] = False
    (tmp_path / "conjunto.json").write_text(json.dumps(datos), encoding="utf-8")
    with pytest.raises(ErrorDeEntrada, match="permitir_llm"):
        evaluar(tmp_path / "conjunto.json", "llm", "claude-haiku-5-5", cliente=ClienteFalso([]))


def test_la_ia_no_convierte_la_validez_de_la_oferta_en_garantia(caso_tmp):
    b = texto_de("B.txt") + "Validez de la oferta: 30 días.\n"
    citas = CITAS_B + [{"campo": "garantia", "linea": 12, "cita": "30 días"}]
    res = correr(caso_tmp, {"B.txt": b}, ClienteFalso(citas))
    garantia = res.cotizaciones[0].campos["garantia"]
    assert garantia.estado == "faltante" and not garantia.valores()
    assert any("validez" in n for m in garantia.menciones for n in m.notas)
