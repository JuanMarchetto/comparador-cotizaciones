# Comparador de cotizaciones

Ejercicio técnico con un caso ficticio. Compara cotizaciones de grupos electrógenos contra un requisito de **al menos 1.200 kW COP**:

- extrae cada dato con su ubicación exacta en el documento (archivo, línea, columnas y texto literal);
- detecta duplicados y faltantes;
- compara sin suponer equivalencias de potencia;
- registra cada decisión con su regla y su evidencia;
- genera un reporte y borradores de consulta a los proveedores, que **no se envían**.

![Demo: la comparación en la terminal, las opciones del reporte, el borrador para B, la revisión de una persona, el registro de decisiones y la evaluación](demo/demo.gif)

## Resultado del caso

| Oferta | Potencia declarada | ¿≥ 1.200 kW COP? | Precio USD | Entrega | Garantía |
|---|---|---|---|---|---|
| A | 1.200 kW COP | **Cumple** | 185.000 | 21 días | 12 meses |
| C | 1.250 kW COP | **Cumple** | 187.000 (EUR 170.000 × 1,10) | 35 días | *falta* |
| B | 1.500 kVA PRP | **No comparable** | 160.000 | 14 días | *falta* |
| A2 | *copia exacta de A (mismo SHA-256): excluida* | | | | |

- **B no se convierte.** kVA no es kW (hace falta el factor de potencia) y PRP no es COP (la potencia continua la fija el fabricante). El atajo habitual, 1.500 kVA × 0,8 = 1.200 kW, haría que B "cumpla" y gane por USD 25.000, con un número que además sería PRP y no COP. El sistema le pregunta al proveedor.
- **Falta la garantía de B y la de C.** El enunciado solo dice que falta la de C: la de B aparece porque los faltantes se controlan contra una lista de campos requeridos.
- **Entre las que cumplen, A es la más barata y la única con todos los datos.** El orden entre A y C se invierte si 1 EUR < 1,0882 USD.
- **Sugerencia, no decisión:** esperar la respuesta de B antes de adjudicar. Decide una persona.

Salida completa, generada por el código y verificada por los tests: [reporte](ejemplo_salida/reporte.md) · [borrador para B](ejemplo_salida/borradores/consulta_B.md) · [borrador para C](ejemplo_salida/borradores/consulta_C.md) · [registro de decisiones](ejemplo_salida/decisiones.jsonl) · [datos.json](ejemplo_salida/datos.json) · [CSV](ejemplo_salida/comparacion.csv).

## Cómo correrlo

Requisitos: Python 3.10 o superior. No tiene dependencias para correr; los tests usan pytest.

```bash
git clone https://github.com/JuanMarchetto/comparador-cotizaciones
cd comparador-cotizaciones
make demo        # equivale a: PYTHONPATH=src python3 -m cotizaciones comparar
```

Deja en `salida/` el reporte (`reporte.md`), el registro (`decisiones.jsonl`), la exportación (`datos.json` y `comparacion.csv`) y los borradores (`borradores/`).

Tests y evaluación del extractor, con [uv](https://docs.astral.sh/uv/):

```bash
uv run pytest    # 114 tests (uno usa el SDK opcional de IA: corre con `uv run --extra llm pytest`)
make eval        # precisión por campo sobre el conjunto de evaluación: 55/55
```

Sin uv, en un entorno virtual:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
make test
```

Para dejar constancia de lo que una persona decide con un borrador (el sistema igual no envía nada):

```bash
PYTHONPATH=src python3 -m cotizaciones revisar --borrador consulta_B.md --decision aprobar --por "Compras"
```

Con otro caso: una carpeta con `solicitud.json` y `cotizaciones/*.txt`, y después `PYTHONPATH=src python3 -m cotizaciones comparar <carpeta> --salida <otra carpeta>`.

### Extractor con IA (opcional)

Por defecto, la extracción usa reglas deterministas, sin red y sin costo. El extractor con IA usa la API de Claude:

```bash
pip install -e '.[llm]'
export ANTHROPIC_API_KEY=...       # o `ant auth login`
# en solicitud.json: "permitir_llm": true  (política de datos: ¿pueden estos documentos salir a un proveedor de IA?)
cotizaciones comparar --extractor llm
cotizaciones evaluar --extractor llm --modelo claude-haiku-5-5   # medir antes de cambiar de modelo
```

El modelo solo **señala** dónde está cada dato: devuelve una línea y una cita literal. El código verifica que la cita exista en el documento, lee el valor de ese texto y lo contrasta con las reglas. Si no coinciden, el campo queda para revisión humana. El esquema de respuesta no tiene ningún campo para devolver un valor, así que el modelo no puede poner un número en el reporte.

**Qué agrega y cuándo conviene.** Las reglas cubren las formas de escribir que ya conocen: etiquetas como "Garantía", "Entrega" o "Precio", tablas, texto corrido, español e inglés. La IA sirve para lo que las reglas no anticipan, como "Cobertura de fábrica por 18 meses", y como segunda lectura independiente: si las dos coinciden, el dato pasa; si no, lo mira una persona. Conviene activarla cuando lleguen formatos nuevos, después de medirla con `evaluar --extractor llm` sobre documentos de ese tipo. Para el caso del enunciado no hace falta: las reglas extraen todo.

## Qué pide el enunciado y dónde está

| Pedido | Dónde |
|---|---|
| Extraer datos con referencia a la fuente | Tabla de trazabilidad del [reporte](ejemplo_salida/reporte.md#trazabilidad-cada-dato-con-su-fuente) y [`datos.json`](ejemplo_salida/datos.json). Test: `test_cada_valor_apunta_a_su_texto_exacto`. |
| Detectar duplicados | SHA-256 para copias exactas y huella por proveedor para reenvíos ([decisiones](DECISIONES.md#duplicados)). |
| Detectar faltantes | Contra `campos_requeridos` de [`solicitud.json`](datos/caso_ficticio/solicitud.json). |
| Comparar sin asumir equivalencias de potencia | [`comparacion.py`](src/cotizaciones/comparacion.py) (`evaluar_potencia`) y [decisiones](DECISIONES.md#potencia-qué-se-compara-y-qué-no). |
| Registrar decisiones | [`decisiones.jsonl`](ejemplo_salida/decisiones.jsonl): 29 decisiones, cada una con regla, motivo y evidencia. Las decisiones humanas van en `registro_humano.jsonl`. |
| Generar reporte | [`ejemplo_salida/reporte.md`](ejemplo_salida/reporte.md) |
| Borrador de consulta, sin enviar | [`ejemplo_salida/borradores/`](ejemplo_salida/borradores/). No existe código de envío: lo verifica [`test_arquitectura.py`](tests/test_arquitectura.py). |
| Código, instrucciones y demo | Este repositorio, esta página y [`demo/demo.gif`](demo/demo.gif) |
| Decisiones de seguridad, errores y costos | [`DECISIONES.md`](DECISIONES.md) |
| Sin credenciales ni datos reales | Proveedores y documentos ficticios, correos con dominios `.example` (reservados por el RFC 2606), ninguna clave en el repositorio. |

## Cómo funciona

```mermaid
flowchart LR
    D[Documentos] --> I[Ingesta<br/>SHA-256, límites,<br/>UTF-8 estricto]
    I --> X[Duplicados<br/>exactos]
    X --> E[Extracción<br/>reglas, o IA<br/>verificada]
    E --> P[Duplicados<br/>probables]
    P --> C[Faltantes y<br/>comparación]
    C --> R[Reporte,<br/>registro, datos]
    C --> B[Borradores<br/>NO enviados]
    B --> H{Persona}
```

Valen cuatro reglas:

1. Los números los calcula el código.
2. El sistema no envía nada.
3. Decide una persona.
4. Ante la duda, no elegir: marcar y preguntar.

El detalle y sus razones, en [DECISIONES.md](DECISIONES.md).

```
datos/caso_ficticio/     solicitud.json y las cuatro cotizaciones (A2 es una copia byte a byte de A)
src/cotizaciones/        ingesta, parseo, extracción (reglas e IA), comparación, borradores, salida, CLI
evals/                   conjunto de evaluación: 11 documentos (los 3 del caso y 8 propios) con valores esperados por campo
tests/                   114 tests: caso, casos difíciles, robustez, IA con cliente simulado, CLI y arquitectura
ejemplo_salida/          salida publicada, igual byte a byte a la que genera el código
demo/                    demo.gif y el guion para grabarla (vhs)
```

Los documentos del caso agregan solo lo necesario para que parezcan documentos (remitente, asunto, número de cotización), en tres formatos distintos: correo, tabla y texto corrido. Los datos comparables son exactamente los del enunciado.

## Uso de IA

Hecho con asistencia de IA (Claude Code), como permite el enunciado. Los commits lo indican.

## Licencia

© 2026 JuanMarchetto. Todos los derechos reservados. Se publica para que pueda evaluarse. Cualquier uso productivo requiere un acuerdo previo.
