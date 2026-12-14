"""Acceptance tests: the fictitious case from the exercise, one test per requirement."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from conftest import CASO, FECHA, RAIZ

from cotizaciones.modelos import Potencia
from cotizaciones.pipeline import ejecutar
from cotizaciones.salida import escribir


def test_a2_es_duplicado_exacto_de_a_y_queda_registrado(resultado):
    por_id = {c.id: c for c in resultado.cotizaciones}
    assert por_id["A2"].duplicado_de == "A"
    assert por_id["A2"].campos == {}  # not extracted again
    assert "A2" not in resultado.comparacion.evaluaciones
    [dup] = [d for d in resultado.registro.decisiones if d.regla == "DUP-01"]
    assert dup.sujeto == "A2" and "SHA-256" in dup.motivo


def test_b_no_es_comparable_y_no_se_convierte_a_kw(resultado):
    e = resultado.comparacion.evaluaciones["B"]
    assert e.potencia == "no_comparable"
    assert "factor de potencia" in e.potencia_motivos[0]
    b = next(c for c in resultado.cotizaciones if c.id == "B")
    potencias = [m.valor for m in b.campos["potencia"].menciones]
    assert potencias == [Potencia(Decimal("1500"), "kVA", "PRP")]  # no kW value was made up
    assert "B" not in resultado.comparacion.ranking


def test_a_y_c_cumplen_con_la_mencion_que_lo_prueba(resultado):
    evals = resultado.comparacion.evaluaciones
    assert evals["A"].potencia == "cumple"  # 1.200 >= 1.200: the boundary is inclusive
    assert evals["C"].potencia == "cumple"
    assert evals["A"].potencia_usada.fuente.ref() == "cotizaciones/A.txt:11:11-22"


def test_c_se_convierte_con_la_tasa_del_caso(resultado):
    e = resultado.comparacion.evaluaciones["C"]
    assert e.precio == Decimal("187000.00")
    assert "EUR 170.000 × 1,10 = USD 187.000" in e.precio_nota


def test_faltan_las_garantias_de_b_y_c(resultado):
    evals = resultado.comparacion.evaluaciones
    assert evals["A"].faltantes == []
    assert evals["B"].faltantes == ["garantia"]  # the case never mentions it: easy to miss
    assert evals["C"].faltantes == ["garantia"]


def test_orden_y_sensibilidad_al_tipo_de_cambio(resultado):
    comp = resultado.comparacion
    assert comp.ranking == ["A", "C"]
    assert any("1,0882" in s for s in comp.sensibilidad)  # 185.000 / 170.000
    assert "La decisión es de una persona" in comp.sugerencia


def test_borradores_solo_para_b_y_c_y_marcados_no_enviados(resultado):
    assert set(resultado.borradores) == {"consulta_B.md", "consulta_C.md"}
    b, c = resultado.borradores["consulta_B.md"], resultado.borradores["consulta_C.md"]
    for texto in (b, c):
        assert "NO ENVIADO" in texto and "no tiene ninguna función de envío" in texto
    assert "«1.500 kVA PRP»" in b and "factor de potencia" in b and "garantía" in b
    assert "Potencia" not in c and "garantía" in c
    assert "cotizaciones@proveedor-b.example" in b


def test_cada_valor_apunta_a_su_texto_exacto(resultado):
    for c in resultado.cotizaciones:
        for campo in c.campos.values():
            for m in campo.menciones:
                f = m.fuente
                linea = c.documento.lineas[f.linea - 1]
                assert linea[f.col_inicio - 1 : f.col_fin] == f.texto, f.ref()


def test_registro_cubre_cada_decision(resultado):
    reglas = {d.regla for d in resultado.registro.decisiones}
    assert {"ING-01", "DUP-01", "EXT-01", "FAL-01", "CMP-01", "CMP-03", "MON-01", "ORD-01", "ORD-02", "SUG-01", "BOR-01"} <= reglas
    assert [d.n for d in resultado.registro.decisiones] == list(range(1, len(resultado.registro.decisiones) + 1))


def test_salida_reproducible_e_igual_al_ejemplo_publicado(tmp_path: Path):
    """The committed ejemplo_salida/ must be exactly what the code produces. Regenerate it
    with `make ejemplo` after any change."""
    escribir(ejecutar(CASO, fecha=FECHA), tmp_path / "a")
    escribir(ejecutar(CASO, fecha=FECHA), tmp_path / "b")
    ejemplo = RAIZ / "ejemplo_salida"
    generados = sorted(p.relative_to(tmp_path / "a") for p in (tmp_path / "a").rglob("*") if p.is_file())
    publicados = sorted(p.relative_to(ejemplo) for p in ejemplo.rglob("*") if p.is_file())
    assert generados == publicados
    for relativo in generados:
        actual = (tmp_path / "a" / relativo).read_bytes()
        assert actual == (tmp_path / "b" / relativo).read_bytes(), relativo
        assert actual == (ejemplo / relativo).read_bytes(), f"{relativo} desactualizado: correr `make ejemplo`"


def test_salida_sin_rutas_absolutas(tmp_path: Path):
    escribir(ejecutar(CASO, fecha=FECHA), tmp_path)
    for archivo in tmp_path.rglob("*"):
        if archivo.is_file():
            contenido = archivo.read_text(encoding="utf-8")
            assert str(RAIZ) not in contenido and str(tmp_path) not in contenido, archivo.name


def test_exportacion_json_es_consistente(tmp_path: Path):
    escribir(ejecutar(CASO, fecha=FECHA), tmp_path)
    datos = json.loads((tmp_path / "datos.json").read_text(encoding="utf-8"))
    assert datos["ranking"] == ["A", "C"]
    assert set(datos["cotizaciones"]) == {"A", "B", "C"}
    assert datos["cotizaciones"]["C"]["evaluacion"]["precio_comparable"] == "187000"
    assert datos["uso_llm"] is None
