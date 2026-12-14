from decimal import Decimal

import pytest

from cotizaciones.parseo import duraciones, importes, parse_numero, potencias


@pytest.mark.parametrize(
    "texto, esperado, ambiguo",
    [
        ("1.200", "1200", True),  # Spanish thousands separator
        ("1,250", "1250", True),  # English thousands separator
        ("185.000,00", "185000.00", False),
        ("170,000.50", "170000.50", False),
        ("1.200.000", "1200000", False),
        ("1,5", "1.5", False),  # decimal comma
        ("1.5", "1.5", False),
        ("21", "21", False),
    ],
)
def test_numeros_en_ambas_notaciones(texto, esperado, ambiguo):
    valor, notas = parse_numero(texto)
    assert valor == Decimal(esperado)
    assert bool(notas) == ambiguo  # an ambiguous reading is always written down


def test_potencia_con_unidad_y_regimen():
    [h] = potencias("Grupo electrógeno                   1.500 kVA PRP")
    assert h.valor.canonico() == "1500 kVA PRP"


def test_mw_se_convierte_exacto_a_kw():
    [h] = potencias("Potencia: 1,2 MW COP")
    assert h.valor.canonico() == "1200 kW COP"
    assert any("MW → kW" in n for n in h.notas)


def test_kwh_no_es_potencia_y_kwm_no_es_kw():
    assert potencias("consumo de 1.200 kWh") == []
    [h] = potencias("motor de 1.600 kWm")
    assert h.valor.unidad == "kWm"


def test_regimen_de_la_linea_solo_si_es_unico():
    a, b = potencias("1.500 kVA / 1.200 kW PRP")
    assert (a.valor.regimen, b.valor.regimen) == ("PRP", "PRP")
    sin, prp, cop = potencias("1.500 kVA / 1.200 kWe PRP - 1.100 kWe COP")
    assert sin.valor.regimen is None and prp.valor.regimen == "PRP" and cop.valor.regimen == "COP"


def test_cop_junto_a_un_numero_es_moneda_no_regimen():
    [h] = potencias("Potencia 1,2 MW - precio COP 750.000.000")
    assert h.valor.regimen is None
    [m] = importes("Precio: COP 750.000.000")
    assert m.valor.canonico() == "750000000 COP"


@pytest.mark.parametrize(
    "texto, canonico",
    [
        ("USD 185.000", "185000 USD"),
        ("EUR 170,000.00", "170000 EUR"),
        ("US$ 1.200,50", "1200.5 USD"),
        ("160.000USD", "160000 USD"),
        ("$ 150.000", "150000 ?"),  # "$" alone does not say which currency
    ],
)
def test_importes(texto, canonico):
    [h] = importes(texto)
    assert h.valor.canonico() == canonico


def test_sin_falsos_positivos_de_moneda():
    assert importes("según norma ISO 8528-1") == []
    assert importes("EUROPA 1.000") == []


@pytest.mark.parametrize(
    "texto, canonico",
    [
        ("21 días", "21 días"),
        ("5 weeks", "35 días"),
        ("2 years", "24 meses"),
        ("20 días hábiles", "20 días hábiles"),
        ("14 business days", "14 días hábiles"),
    ],
)
def test_duraciones(texto, canonico):
    [h] = duraciones(texto)
    assert h.valor.canonico() == canonico


@pytest.mark.parametrize(
    "texto, esperado, duda",
    [
        ("185 000", "185000", False),  # regular space
        ("185 000", "185000", False),  # non-breaking space
        ("1 250 000", "1250000", False),  # narrow no-break space
        ("185.000.00", "185000.00", True),  # last group of two digits: probably a decimal, but in doubt
        ("1.200", "1200", False),  # one separator + three digits: thousands, with a note
    ],
)
def test_lectura_de_numeros_con_duda(texto, esperado, duda):
    from cotizaciones.parseo import leer_numero

    valor, _, motivo = leer_numero(texto)
    assert valor == Decimal(esperado)
    assert bool(motivo) == duda


def test_importe_con_espacios_de_miles():
    [m] = importes("Precio total: USD 185 000")
    assert m.valor.canonico() == "185000 USD"


def test_mw_con_separador_ambiguo_queda_en_duda():
    [h] = potencias("Potencia: 1.150 MW COP")
    assert h.duda and "dos lecturas" in h.duda


def test_cop_tras_una_tension_no_es_moneda():
    assert importes("Alternador 400 V COP, 50 Hz") == []
