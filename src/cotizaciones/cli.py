"""Command line: `cotizaciones comparar | revisar | evaluar`.

Exit codes: 0 done; 1 done, but something needs a person (rejected file, API failure on a
document, a value only one extractor found, imperfect evaluation); 2 invalid input or
configuration, nothing written.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .comparacion import NOMBRES, orden
from .extraccion_llm import MODELO_POR_DEFECTO, ErrorDeConfiguracionLLM
from .formato import es, plural
from .ingesta import ErrorDeEntrada


def main(argv: list[str] | None = None) -> int:
    # A console that is not UTF-8 (Windows with redirected output) must not turn a finished
    # run into a traceback: unknown characters are replaced instead.
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        prog="cotizaciones",
        description="Compara cotizaciones de proveedores con trazabilidad a la fuente (caso ficticio).",
    )
    sub = parser.add_subparsers(dest="comando", required=True)

    p = sub.add_parser("comparar", help="extrae, deduplica, compara y genera reporte, registro y borradores")
    p.add_argument("caso", nargs="?", type=Path, default=Path("datos/caso_ficticio"),
                   help="carpeta con solicitud.json y cotizaciones/ (por defecto: %(default)s)")
    p.add_argument("--salida", type=Path, default=Path("salida"), help="carpeta de resultados (por defecto: %(default)s)")
    p.add_argument("--extractor", choices=["reglas", "llm"], default="reglas",
                   help="reglas: determinista y sin red (por defecto). llm: Claude API, verificado contra las reglas")
    p.add_argument("--modelo", default=MODELO_POR_DEFECTO, help="modelo para --extractor llm (por defecto: %(default)s)")

    r = sub.add_parser("revisar", help="registra la decisión de una persona sobre un borrador. No envía nada")
    r.add_argument("--salida", type=Path, default=Path("salida"),
                   help="carpeta donde escribió `comparar` (por defecto: %(default)s)")
    r.add_argument("--borrador", required=True, help="nombre del archivo, por ejemplo consulta_B.md")
    r.add_argument("--decision", required=True, choices=["aprobar", "editar", "descartar"],
                   help="qué se hizo con el borrador")
    r.add_argument("--por", required=True, help="quién decide (nombre o rol; no puede quedar vacío)")
    r.add_argument("--nota", default="", help="comentario libre (opcional)")

    e = sub.add_parser("evaluar", help="mide la precisión del extractor contra el conjunto de evaluación")
    e.add_argument("--conjunto", type=Path, default=Path("evals/conjunto.json"),
                   help="archivo con los documentos y los valores esperados (por defecto: %(default)s)")
    e.add_argument("--extractor", choices=["reglas", "llm"], default="reglas",
                   help="reglas (por defecto) o llm: con llm se puntúa la respuesta del modelo sin cruzarla con las reglas")
    e.add_argument("--modelo", default=MODELO_POR_DEFECTO, help="modelo para --extractor llm (por defecto: %(default)s)")

    args = parser.parse_args(argv)
    try:
        if args.comando == "comparar":
            return _comparar(args)
        if args.comando == "revisar":
            return _revisar(args)
        return _evaluar(args)
    except (ErrorDeEntrada, ErrorDeConfiguracionLLM) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def _comparar(args: argparse.Namespace) -> int:
    from .pipeline import ejecutar
    from .salida import escribir

    res = ejecutar(args.caso, extractor=args.extractor, modelo=args.modelo)
    archivos = escribir(res, args.salida)
    print(_resumen(res, archivos))
    return 1 if res.requiere_revision else 0


def _resumen(res, archivos: dict[str, Path]) -> str:
    from .salida import _vigentes

    sol, comp = res.solicitud, res.comparacion
    req = sol.requisito
    duplicados = [c for c in res.cotizaciones if c.duplicado_de]
    vigentes = _vigentes(res)
    posibles = [c for c in vigentes if c.posible_duplicado_de]
    lineas = [
        f"Comparación {sol.id} · extractor: {res.extractor} · corrida {res.corrida}",
        f"{plural(len(res.cotizaciones), 'documento')} · {plural(len(vigentes), 'oferta única', 'ofertas únicas')} · "
        f"{plural(len(duplicados), 'duplicado')}"
        + (f" ({', '.join(f'{c.id} = copia exacta de {c.duplicado_de}' for c in duplicados)})" if duplicados else "")
        + (f" · posible reenvío: {', '.join(f'{c.id} de {c.posible_duplicado_de}' for c in posibles)}" if posibles else ""),
        "",
    ]
    estado = {"cumple": "cumple", "no_cumple": "NO CUMPLE", "no_comparable": "NO COMPARABLE", "sin_dato": "SIN DATO", "conflicto": "CONFLICTO"}

    def celda(campo) -> str:
        if campo.estado in ("faltante", "conflicto"):
            return "FALTA" if campo.estado == "faltante" else "CONFLICTO"
        return " / ".join(v.canonico() if campo.nombre != "potencia" else f"{es(v.valor)} {v.unidad} {v.regimen or '?'}" for v in campo.valores())

    filas = [["Oferta", "Potencia declarada", f"≥ {es(req.minimo)} {req.unidad} {req.regimen}", f"Precio {sol.moneda}", "Entrega", "Garantía"]]
    for c in vigentes:
        e = comp.evaluaciones[c.id]
        campo_precio = c.campos["precio"]
        if e.precio is not None:
            precio = es(e.precio)
            original = campo_precio.valor()
            if original.moneda != sol.moneda:
                precio += f" ({original.moneda} {es(original.monto)})"
        else:
            precio = celda(campo_precio) if campo_precio.estado in ("faltante", "conflicto") else "NO COMPARABLE"
        oferta = c.id + (f" (¿reenvío de {c.posible_duplicado_de}?)" if c.posible_duplicado_de else "")
        filas.append([oferta, celda(c.campos["potencia"]), estado[e.potencia], precio, celda(c.campos["plazo_entrega"]), celda(c.campos["garantia"])])
    anchos = [max(len(f[i]) for f in filas) for i in range(len(filas[0]))]
    lineas += ["  ".join(v.ljust(a) for v, a in zip(fila, anchos)).rstrip() for fila in filas]
    lineas.append("")
    faltantes = [f"{c.id}: {NOMBRES[f]}" for c in vigentes for f in comp.evaluaciones[c.id].faltantes]
    if faltantes:
        lineas.append("Faltantes: " + " · ".join(faltantes))
    a_verificar = [f"{c.id}: {NOMBRES[f]}" for c in vigentes for f in comp.evaluaciones[c.id].revisar]
    if a_verificar:
        lineas.append("A verificar a mano: " + " · ".join(a_verificar))
    if comp.ranking:
        lineas.append("Orden por precio entre las que cumplen: " + orden(comp.ranking, comp.evaluaciones))
    lineas.append("")
    if res.borradores:
        lineas.append("Borradores, NO enviados: " + ", ".join(str(archivos[n]) for n in res.borradores))
    lineas.append(f"Decisiones registradas: {len(res.registro.decisiones)} en {archivos['decisiones']}")
    lineas.append(f"Reporte: {archivos['reporte']}")
    if res.requiere_revision:
        lineas.append("ATENCIÓN: hay datos o documentos que requieren revisión manual (ver el reporte).")
    return "\n".join(lineas)


def _revisar(args: argparse.Namespace) -> int:
    if not args.por.strip():
        raise ErrorDeEntrada("--por no puede quedar vacío: la decisión tiene que tener un responsable")
    nombre = Path(args.borrador).name  # only a file name: no path can escape the drafts folder
    borrador = args.salida / "borradores" / nombre
    if not borrador.is_file():
        raise ErrorDeEntrada(f"no existe el borrador {borrador}")
    try:
        corrida = json.loads((args.salida / "datos.json").read_text(encoding="utf-8"))["corrida"]
    except (FileNotFoundError, KeyError, json.JSONDecodeError):
        raise ErrorDeEntrada(f"{args.salida} no tiene un datos.json válido: ¿corriste `comparar`?") from None
    entrada = {
        "fecha_hora": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "corrida": corrida,
        "borrador": nombre,
        # The hash ties the decision to the exact text that was reviewed.
        "sha256_borrador": hashlib.sha256(borrador.read_bytes()).hexdigest(),
        "decision": args.decision,
        "por": args.por.strip(),
        "nota": args.nota,
        "actor": "humano",
    }
    with (args.salida / "registro_humano.jsonl").open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(entrada, ensure_ascii=False) + "\n")
    print(f"Registrado: {args.decision} {nombre} por {args.por} en {args.salida / 'registro_humano.jsonl'}")
    print("Este sistema no envía correos. Si aprobaste, el envío lo hace una persona por el canal habitual.")
    return 0


def _evaluar(args: argparse.Namespace) -> int:
    from .evaluacion import CAMPOS_EVALUADOS, evaluar

    res = evaluar(args.conjunto, args.extractor, args.modelo)
    print(f"Conjunto: {args.conjunto} · extractor: {args.extractor}" + (f" ({args.modelo})" if args.extractor == "llm" else ""))
    print()
    total_ok = total = 0
    for nombre in CAMPOS_EVALUADOS:
        ok, n = res.aciertos.get(nombre, 0), res.totales.get(nombre, 0)
        total_ok, total = total_ok + ok, total + n
        print(f"  {NOMBRES[nombre]:<17} {ok:>3}/{n}")
    print(f"  {'total':<17} {total_ok:>3}/{total}")
    if args.extractor == "llm":
        costo = res.uso.costo_usd()
        print(f"\nLlamadas: {res.uso.llamadas} · tokens: {res.uso.tokens} · costo: " + (f"USD {costo:.4f}" if costo is not None else "precio desconocido"))
        for doc in res.sin_respuesta:
            print(f"  SIN RESPUESTA {doc}: sus campos cuentan como fallas")
    for falla in res.fallas:
        print(f"  FALLA {falla}")
    return 0 if res.perfecto else 1


if __name__ == "__main__":
    sys.exit(main())
