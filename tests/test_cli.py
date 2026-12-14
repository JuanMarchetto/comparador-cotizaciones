from __future__ import annotations

import hashlib
import json

from conftest import CASO

from cotizaciones.cli import main


def test_comparar_escribe_todo_y_resume(tmp_path, capsys):
    assert main(["comparar", str(CASO), "--salida", str(tmp_path)]) == 0
    salida = capsys.readouterr().out
    assert "NO COMPARABLE" in salida and "A2 = copia exacta de A" in salida and "NO enviados" in salida
    for nombre in ("reporte.md", "datos.json", "comparacion.csv", "decisiones.jsonl", "borradores/consulta_B.md"):
        assert (tmp_path / nombre).is_file()


def test_revisar_registra_la_decision_atada_al_texto(tmp_path, capsys):
    main(["comparar", str(CASO), "--salida", str(tmp_path)])
    codigo = main(["revisar", "--salida", str(tmp_path), "--borrador", "consulta_B.md",
                   "--decision", "aprobar", "--por", "Compras", "--nota", "enviar hoy"])
    assert codigo == 0
    [linea] = (tmp_path / "registro_humano.jsonl").read_text(encoding="utf-8").splitlines()
    entrada = json.loads(linea)
    esperado = hashlib.sha256((tmp_path / "borradores" / "consulta_B.md").read_bytes()).hexdigest()
    assert entrada["sha256_borrador"] == esperado and entrada["actor"] == "humano"
    assert "no envía correos" in capsys.readouterr().out


def test_revisar_no_sale_de_la_carpeta_de_borradores(tmp_path):
    main(["comparar", str(CASO), "--salida", str(tmp_path)])
    assert main(["revisar", "--salida", str(tmp_path), "--borrador", "../datos.json", "--decision", "aprobar", "--por", "x"]) == 2


def test_errores_de_entrada_devuelven_2(tmp_path, capsys):
    assert main(["comparar", str(tmp_path / "no_existe"), "--salida", str(tmp_path / "s")]) == 2
    assert "error:" in capsys.readouterr().err
    assert not (tmp_path / "s").exists()


def test_evaluar_pasa_con_reglas(capsys):
    from conftest import RAIZ

    assert main(["evaluar", "--conjunto", str(RAIZ / "evals" / "conjunto.json")]) == 0
    assert "40/40" in capsys.readouterr().out
