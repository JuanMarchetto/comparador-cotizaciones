"""Variants of the case that a careful reviewer would try. Each one failed silently, or gave
a wrong answer, in an earlier version."""

from __future__ import annotations

import json
import time

import pytest
from conftest import CASO, FECHA, texto_de

from cotizaciones.ingesta import ErrorDeEntrada, cargar_solicitud
from cotizaciones.pipeline import ejecutar


def correr(caso_tmp, documentos: dict[str, str], solicitud: str | None = None):
    return ejecutar(caso_tmp(documentos, solicitud=solicitud), fecha=FECHA)


def caso_base(**cambios: str) -> dict[str, str]:
    """A, B and C from the case, with some documents replaced."""
    docs = {n: texto_de(n) for n in ("A.txt", "B.txt", "C.txt")}
    docs.update(cambios)
    return docs


# --- Power: an echo of the request is not the offered power ----------------------------


@pytest.mark.parametrize(
    "linea",
    [
        "Ref.: su solicitud SOL-0001, grupo electrógeno de al menos 1.200 kW COP",
        "Nota: el equipo ofertado no alcanza los 1.200 kW COP solicitados.",
        "RE: Pedido de cotización grupo 1.200 kW COP",
    ],
)
def test_eco_del_pedido_no_vuelve_comparable_a_b(caso_tmp, linea):
    res = correr(caso_tmp, caso_base(**{"B.txt": texto_de("B.txt") + linea + "\n"}))
    e = res.comparacion.evaluaciones["B"]
    assert e.potencia == "no_comparable"
    assert "repite lo pedido" in e.potencia_motivos[0]
    assert res.comparacion.ranking == ["A", "C"]
    borrador = res.borradores["consulta_B.md"]
    assert "1.200 kW COP" not in borrador.split("Nuestro requisito")[0].split("Estimados")[1]


def test_eco_sin_pista_en_otra_linea_se_pregunta(caso_tmp):
    # Exactly the requested figure on one line and the real rating on another: the system
    # cannot tell an echo from a spec sheet, so it asks instead of ranking B first.
    b = texto_de("B.txt").replace("PROVEEDOR B\n", "PROVEEDOR B\nAsunto: Grupo electrógeno 1.200 kW COP\n")
    res = correr(caso_tmp, caso_base(**{"B.txt": b}))
    assert res.comparacion.evaluaciones["B"].potencia == "conflicto"
    assert "B" not in res.comparacion.ranking
    assert "más de una potencia" in res.borradores["consulta_B.md"]


def test_eco_del_pedido_con_otro_valor_en_kw_cop_no_es_conflicto(caso_tmp):
    # Extraction sees two kW COP values and marks a conflict; the echo explains it.
    a = texto_de("A.txt").replace("1.200 kW COP", "1.100 kW COP")
    a = "RE: Solicitud de grupo electrógeno de al menos 1.200 kW COP\n" + a
    res = correr(caso_tmp, caso_base(**{"A.txt": a}))
    e = res.comparacion.evaluaciones["A"]
    assert e.potencia == "no_cumple" and "repite lo pedido" in e.potencia_motivos[0]
    assert "potencia" not in e.conflictos and res.comparacion.ranking == ["C"]


def test_varias_potencias_en_la_misma_linea_no_son_eco(caso_tmp):
    a = texto_de("A.txt").replace("Potencia: 1.200 kW COP", "Potencia: 1.200 kW COP / 1.320 kW PRP / 1.650 kVA")
    res = correr(caso_tmp, caso_base(**{"A.txt": a}))
    assert res.comparacion.evaluaciones["A"].potencia == "cumple"


def test_mw_con_separador_ambiguo_se_pregunta(caso_tmp):
    c = texto_de("C.txt").replace("1.250 kW COP", "1.150 MW COP")
    res = correr(caso_tmp, caso_base(**{"C.txt": c}))
    e = res.comparacion.evaluaciones["C"]
    assert e.potencia == "conflicto" and "admite dos lecturas" in e.potencia_motivos[0]
    assert "admite más de una lectura" in res.borradores["consulta_C.md"]


def test_kwm_pide_la_potencia_electrica_por_el_motivo_correcto(caso_tmp):
    b = texto_de("B.txt").replace("1.500 kVA PRP", "1.600 kWm COP")
    borrador = correr(caso_tmp, caso_base(**{"B.txt": b})).borradores["consulta_B.md"]
    assert "rendimiento del alternador" in borrador and "factor de potencia" not in borrador


# --- Numbers ---------------------------------------------------------------------------


def test_miles_con_espacio_se_leen_completos(caso_tmp):
    c = texto_de("C.txt").replace("EUR 170.000", "EUR 170 000")
    a = texto_de("A.txt").replace("1.200 kW COP", "1 200 kW COP")
    res = correr(caso_tmp, caso_base(**{"A.txt": a, "C.txt": c}))
    assert res.comparacion.evaluaciones["C"].precio_nota == "EUR 170.000 × 1,10 = USD 187.000"
    assert res.comparacion.evaluaciones["A"].potencia == "cumple"
    assert res.comparacion.ranking == ["A", "C"]


@pytest.mark.parametrize("linea", ["Alternador 400 V COP 50 Hz", "Régimen COP 1.250 kW"])
def test_cop_junto_a_una_medida_no_es_un_precio(caso_tmp, linea):
    a = texto_de("A.txt") + linea + "\n"
    res = correr(caso_tmp, caso_base(**{"A.txt": a}))
    assert res.cotizaciones[0].campos["precio"].valor().canonico() == "185000 USD"


def test_cop_despues_de_una_unidad_es_regimen_no_moneda(caso_tmp):
    a = texto_de("A.txt").replace("Potencia: 1.200 kW COP", "Potencia: 1.200 kW COP 400 V 50 Hz")
    res = correr(caso_tmp, caso_base(**{"A.txt": a}))
    precio = res.cotizaciones[0].campos["precio"]
    assert precio.estado == "ok" and precio.valor().canonico() == "185000 USD"
    assert res.comparacion.ranking == ["A", "C"]


def test_mismo_signo_para_miles_y_decimales_se_pregunta(caso_tmp):
    a = texto_de("A.txt").replace("USD 185.000", "USD 185.000.00")
    res = correr(caso_tmp, caso_base(**{"A.txt": a}))
    assert res.comparacion.evaluaciones["A"].conflictos == ["precio"]
    assert "admite más de una lectura" in res.borradores["consulta_A.md"]


def test_precio_neto_y_con_iva_del_mismo_documento_no_es_conflicto(caso_tmp):
    a = texto_de("A.txt").replace("USD 185.000", "USD 185.000 + IVA (USD 204.425 IVA incluido)")
    res = correr(caso_tmp, caso_base(**{"A.txt": a}))
    precio = res.cotizaciones[0].campos["precio"]
    assert precio.estado == "ok" and precio.valor().canonico() == "185000 USD sin IVA"
    assert res.comparacion.ranking == ["A", "C"]


@pytest.mark.parametrize(
    "linea",
    [
        "Forma de pago: anticipo de USD 55.500, saldo a 30 días de la entrega",
        # The heading covers the whole line, even past " y ".
        "Forma de pago: 50% con la orden y 50% contra entrega a 30 días",
    ],
)
def test_importes_de_la_forma_de_pago_no_son_el_precio(caso_tmp, linea):
    a = texto_de("A.txt") + linea + "\n"
    res = correr(caso_tmp, caso_base(**{"A.txt": a}))
    campos = res.cotizaciones[0].campos
    assert campos["precio"].valor().canonico() == "185000 USD"
    assert campos["plazo_entrega"].valor().canonico() == "21 días"


# --- Delivery time and warranty --------------------------------------------------------


def test_etiqueta_despues_del_numero_en_texto_corrido(caso_tmp):
    c = texto_de("C.txt").replace("con entrega a los 35 días.", "con 35 días de entrega y 24 meses de garantía.")
    res = correr(caso_tmp, caso_base(**{"C.txt": c}))
    campos = next(x for x in res.cotizaciones if x.id == "C").campos
    assert campos["plazo_entrega"].valor().canonico() == "35 días"
    assert campos["garantia"].valor().canonico() == "24 meses"
    assert "consulta_C.md" not in res.borradores


def test_validez_de_la_oferta_no_es_plazo_de_entrega(caso_tmp):
    a = texto_de("A.txt") + "Validez de la oferta: 15 días\n"
    res = correr(caso_tmp, caso_base(**{"A.txt": a}))
    assert res.cotizaciones[0].campos["plazo_entrega"].estado == "ok"


def test_dias_habiles_y_corridos_no_se_comparan(caso_tmp):
    b = texto_de("B.txt").replace("14 días", "15 días hábiles")
    opciones = correr(caso_tmp, caso_base(**{"B.txt": b})).comparacion.opciones
    espera_b = next(o for o in opciones if "respuesta de B" in o)
    assert "entregaría antes" not in espera_b


# --- Exchange rate, ties and texts that must stay true ----------------------------------


def test_tasa_con_cuatro_decimales_se_muestra_completa(caso_tmp):
    sol = json.loads((CASO / "solicitud.json").read_text(encoding="utf-8"))
    sol["tipos_de_cambio"][0]["tasa"] = "1.0875"
    res = correr(caso_tmp, caso_base(), solicitud=json.dumps(sol))
    assert res.comparacion.evaluaciones["C"].precio_nota == "EUR 170.000 × 1,0875 = USD 184.875"
    [texto] = res.comparacion.sensibilidad
    assert texto.startswith("Con 1 EUR = 1,0875 USD, C cuesta USD 125 menos que A")


def test_empate_de_precio_no_dice_cero_ni_elige(caso_tmp):
    c = texto_de("C.txt").replace("EUR 170.000", "EUR 168.181,82")
    res = correr(caso_tmp, caso_base(**{"C.txt": c}))
    comp = res.comparacion
    assert "mismo precio" in comp.sugerencia and "USD 0" not in " ".join(comp.opciones + comp.sensibilidad)
    [orden] = [d for d in res.registro.decisiones if d.regla == "ORD-01"]
    assert orden.resultado == "A = C"


def test_conflicto_en_la_mejor_oferta_no_se_presenta_como_completa(caso_tmp):
    a = texto_de("A.txt") + "Garantía: 24 meses\n"
    comp = correr(caso_tmp, caso_base(**{"A.txt": a})).comparacion
    assert "todos los datos requeridos" not in comp.sugerencia
    assert "garantía en conflicto" in comp.sugerencia
    assert "datos completos" not in comp.opciones[0]


def test_si_ninguna_cumple_no_promete_consultas_inexistentes(caso_tmp):
    docs = caso_base(
        **{
            "A.txt": texto_de("A.txt").replace("1.200 kW COP", "1.100 kW COP"),
            "B.txt": texto_de("B.txt").replace("1.500 kVA PRP", "900 kW COP"),
            "C.txt": texto_de("C.txt").replace("1.250 kW COP", "1.000 kW COP"),
        }
    )
    res = correr(caso_tmp, docs)
    assert res.comparacion.ranking == [] and res.borradores == {}
    assert "Ninguna oferta alcanza el requisito" in res.comparacion.sugerencia
    assert "consultas" not in res.comparacion.sugerencia


def test_nombres_de_proveedor_completos_no_se_confunden(caso_tmp):
    a = texto_de("A.txt").replace("Proveedor A", "Proveedor: Generadores Andinos S.A.")
    c = texto_de("C.txt").replace("Proveedor C - Oficina comercial", "Proveedor: Generadores del Sur S.R.L.")
    res = correr(caso_tmp, {"A.txt": a, "C.txt": c.replace("\nProveedor C\n", "\n")})
    nombres = {x.id: x.campos["proveedor"].valor().canonico() for x in res.cotizaciones}
    assert nombres == {"A": "GENERADORES ANDINOS S.A.", "C": "GENERADORES DEL SUR S.R.L."}
    assert not any(d.regla.startswith("DUP") for d in res.registro.decisiones)


# --- Hostile input ---------------------------------------------------------------------


def test_url_del_proveedor_no_queda_como_enlace(caso_tmp):
    b = texto_de("B.txt") + "Garantía: ver condiciones en https://malicioso.example/login o www.malicioso.example\n"
    borrador = correr(caso_tmp, {"B.txt": b}).borradores["consulta_B.md"]
    assert "https://" not in borrador and "www.malicioso" not in borrador
    assert r"https\://malicioso.example" in borrador


def test_nombre_de_archivo_con_markdown_se_rechaza(caso_tmp):
    res = correr(caso_tmp, {"A.txt": texto_de("A.txt"), "B | x](mal) <img>`.txt": texto_de("B.txt")})
    assert [c.id for c in res.cotizaciones] == ["A"]
    assert "nombre del archivo" in res.rechazos[0].motivo


def test_nombre_rechazado_no_se_escapa_del_reporte(caso_tmp, tmp_path):
    from cotizaciones.salida import escribir

    hostil = "x`<img src=x>`[pagar](https:pago.example)\x1b[2J.txt"
    res = correr(caso_tmp, {"A.txt": texto_de("A.txt"), hostil: texto_de("B.txt")})
    assert res.rechazos[0].archivo == "cotizaciones/x`<img src=x>`[pagar](https:pago.example)?[2J.txt"
    escribir(res, tmp_path / "s")
    [linea] = [x for x in (tmp_path / "s" / "reporte.md").read_text(encoding="utf-8").splitlines() if x.startswith("- Documento rechazado")]
    # A two-backtick fence: the single backticks in the name cannot close it.
    assert linea.startswith("- Documento rechazado ``cotizaciones/x`<img src=x>`[pagar](https:pago.example)?[2J.txt``: ")


def test_linea_gigante_se_rechaza_y_lineas_hostiles_no_traban(caso_tmp):
    hostiles = ["a" * 9999, "proveedor" + " " * 9990, "entrega 1 día " * 714, "111 " * 2499, "x@" + "a." * 4998]
    pesado = "\n".join(hostiles * 18)  # about 900 KB, every line under the limit
    inicio = time.perf_counter()
    res = correr(caso_tmp, {"A.txt": texto_de("A.txt"), "Y.txt": "b" * 20_000, "Z.txt": pesado})
    assert time.perf_counter() - inicio < 30  # it was quadratic: minutes to hours
    assert [r.archivo for r in res.rechazos] == ["cotizaciones/Y.txt"]


@pytest.mark.parametrize(
    "requisito, mensaje",
    [
        ({"minimo": "1.200", "unidad": "kW", "regimen": "COP"}, "sin separador de miles"),
        ({"minimo": "1200", "unidad": "HP", "regimen": "COP"}, "no es kW"),
        ({"minimo": "1200", "unidad": "kW", "regimen": "continuo"}, "no es uno de"),
    ],
)
def test_requisito_invalido_se_rechaza(tmp_path, requisito, mensaje):
    sol = json.loads((CASO / "solicitud.json").read_text(encoding="utf-8"))
    sol["requisito_potencia"] = requisito
    (tmp_path / "solicitud.json").write_text(json.dumps(sol), encoding="utf-8")
    with pytest.raises(ErrorDeEntrada, match=mensaje):
        cargar_solicitud(tmp_path / "solicitud.json")


def test_requisito_en_mw_se_normaliza_a_kw(tmp_path):
    sol = json.loads((CASO / "solicitud.json").read_text(encoding="utf-8"))
    sol["requisito_potencia"] = {"minimo": "1.2", "unidad": "MW", "regimen": "cop"}
    (tmp_path / "solicitud.json").write_text(json.dumps(sol), encoding="utf-8")
    req = cargar_solicitud(tmp_path / "solicitud.json").requisito
    assert (req.minimo, req.unidad, req.regimen) == (1200, "kW", "COP")


def test_un_titulo_de_pago_al_final_no_borra_lo_anterior(caso_tmp):
    a = texto_de("A.txt").replace("Plazo de entrega: 21 días", "Entrega 21 días, pago: contado")
    res = correr(caso_tmp, caso_base(**{"A.txt": a}))
    assert res.cotizaciones[0].campos["plazo_entrega"].valor().canonico() == "21 días"


def test_csv_no_deja_formulas_para_la_planilla():
    # Today no document text can start a cell with "=" (names and files are validated before),
    # so this guards the writer itself: a new column must not reopen the hole.
    import csv
    import io

    from cotizaciones.salida import _CsvSeguro

    buf = io.StringIO()
    _CsvSeguro(csv.writer(buf, lineterminator="\n")).writerow(["=HYPERLINK(\"https://x.example\")", "@SUM(A1)", "-1+1", "A", ""])
    assert buf.getvalue().startswith("\"'=HYPERLINK(") and ",'@SUM(A1),'-1+1,A," in buf.getvalue()
