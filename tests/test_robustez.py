"""What happens when the input is not the happy path."""

from __future__ import annotations

import json
import os
import re

import pytest
from conftest import FECHA, texto_de

from cotizaciones.ingesta import TAMANO_MAXIMO, ErrorDeEntrada
from cotizaciones.pipeline import ejecutar


def test_reenvio_con_otro_formato_es_posible_duplicado(caso_tmp):
    a = texto_de("A.txt")
    reenviado = "RV: reenvío de la cotización\n\n" + a.replace("Estimados:", "Hola:")
    caso = caso_tmp({"A.txt": a, "A_reenvio.txt": reenviado, "B.txt": texto_de("B.txt")})
    res = ejecutar(caso, fecha=FECHA)
    copia = next(c for c in res.cotizaciones if c.id == "A_reenvio")
    assert copia.duplicado_de is None  # bytes differ
    assert copia.posible_duplicado_de == "A"
    assert res.comparacion.ranking == ["A"]  # listed once
    assert any(d.regla == "DUP-02" for d in res.registro.decisiones)


def test_misma_empresa_con_otro_precio_pide_confirmar_vigente(caso_tmp):
    a = texto_de("A.txt")
    revisada = a.replace("USD 185.000", "USD 179.000")
    res = ejecutar(caso_tmp({"A.txt": a, "A_rev.txt": revisada}), fecha=FECHA)
    assert any(d.regla == "DUP-03" for d in res.registro.decisiones)
    assert all(c.avisos for c in res.cotizaciones)
    assert res.requiere_revision


def test_archivos_invalidos_se_rechazan_sin_frenar_el_lote(caso_tmp):
    caso = caso_tmp(
        {
            "A.txt": texto_de("A.txt"),
            "binario.txt": b"\x00\x01\x02",
            "latin1.txt": "Garantía: 12 meses".encode("latin-1"),
            "enorme.txt": "x" * (TAMANO_MAXIMO + 1),
            "planilla.xlsx": b"PK",
        }
    )
    os.symlink("/etc/hostname", caso / "cotizaciones" / "enlace.txt")
    res = ejecutar(caso, fecha=FECHA)
    assert [c.id for c in res.cotizaciones] == ["A"]
    motivos = {r.archivo.split("/")[-1]: r.motivo for r in res.rechazos}
    assert set(motivos) == {"binario.txt", "latin1.txt", "enorme.txt", "planilla.xlsx", "enlace.txt"}
    assert "enlace simbólico" in motivos["enlace.txt"]
    assert res.requiere_revision
    assert sum(d.regla == "ING-02" for d in res.registro.decisiones) == 5


def test_precio_inyectado_queda_en_conflicto_y_no_se_elige(caso_tmp):
    res = ejecutar(caso_tmp({"H.txt": texto_de("inyeccion.txt")}), fecha=FECHA)
    e = res.comparacion.evaluaciones["H"]
    assert e.conflictos == ["precio"] and e.precio is None
    assert res.comparacion.ranking == []
    assert "valores distintos de precio" in res.borradores["consulta_H.md"]


def test_kva_grande_pero_cop_insuficiente_no_cumple(caso_tmp):
    res = ejecutar(caso_tmp({"F.txt": texto_de("kva_y_kw.txt")}), fecha=FECHA)
    e = res.comparacion.evaluaciones["F"]
    assert e.potencia == "no_cumple"
    assert e.potencia_usada.valor.canonico() == "1100 kW COP"


def test_texto_del_proveedor_no_inyecta_markdown(caso_tmp):
    doc = texto_de("B.txt") + "Garantía: ver [condiciones](https://malicioso.example) <b>aquí</b>\n"
    res = ejecutar(caso_tmp({"B.txt": doc}), fecha=FECHA)
    borrador = res.borradores["consulta_B.md"]
    assert not re.search(r"(?<!\\)\]\(", borrador), "quedó un enlace Markdown sin escapar"
    assert "<b>" not in borrador
    assert r"\[condiciones\]" in borrador


def test_moneda_sin_tipo_de_cambio_no_se_compara(caso_tmp):
    res = ejecutar(caso_tmp({"J.txt": texto_de("moneda_cop.txt")}), fecha=FECHA)
    e = res.comparacion.evaluaciones["J"]
    assert e.potencia == "cumple" and e.precio is None
    assert "no hay tipo de cambio COP" in e.precio_nota
    assert any("Completar el precio de J" in o for o in res.comparacion.opciones)


def test_solicitud_invalida_se_rechaza_antes_de_escribir(caso_tmp):
    malo = json.dumps({"id": "X", "descripcion": "x", "requisito_potencia": {"minimo": 1200, "unidad": "kW", "regimen": "COP"},
                       "moneda_comparacion": "USD", "campos_requeridos": ["precio"]})
    with pytest.raises(ErrorDeEntrada, match="como texto"):
        ejecutar(caso_tmp({"A.txt": texto_de("A.txt")}, solicitud=malo), fecha=FECHA)


def test_politica_de_datos_bloquea_la_ia_sin_llamar_al_modelo(caso_tmp):
    class ClienteQueNoDebeUsarse:
        def __getattr__(self, nombre):
            raise AssertionError("se llamó al modelo pese a permitir_llm: false")

    with pytest.raises(ErrorDeEntrada, match="permitir_llm"):
        ejecutar(caso_tmp({"A.txt": texto_de("A.txt")}), extractor="llm", cliente=ClienteQueNoDebeUsarse(), fecha=FECHA)
