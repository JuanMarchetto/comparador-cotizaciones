# Comparación de cotizaciones: SOL-0001

> Caso ficticio: proveedores, documentos y tipo de cambio inventados para un ejercicio técnico.

| | |
|---|---|
| Solicitud | Grupo electrógeno de al menos 1.200 kW COP (caso ficticio) |
| Requisito de potencia | al menos 1.200 kW, régimen COP |
| Moneda de comparación | USD. 1 EUR = 1,10 USD (supuesto ficticio del enunciado) |
| Documentos | 4 leídos, 3 ofertas únicas, 1 duplicado, 0 rechazados |
| Extractor | reglas (determinista, sin red) |
| Corrida | `54fe908f755e`, 2026-12-14, versión 0.1.0 |

## Resumen

- **A2 es copia exacta de A** (mismo SHA-256): se excluye de la comparación y queda registrada.
- **Cumplen el requisito:** A (1.200 kW COP), C (1.250 kW COP).
- **B no es comparable:** declara 1.500 kVA PRP. No se convierte a kW COP; hay que preguntarle al proveedor.
- **Faltan datos:** garantía de C; garantía de B.
- **Orden por precio entre las que cumplen:** A (USD 185.000), C (USD 187.000).
- **Borradores de consulta, no enviados:** [consulta_B.md](borradores/consulta_B.md), [consulta_C.md](borradores/consulta_C.md).

**Sugerencia del sistema (no vinculante):** Entre las ofertas que hoy cumplen, A es la de menor precio y tiene todos los datos requeridos. Antes de adjudicar conviene esperar la respuesta de B: si confirma la potencia requerida, podría mejorar el precio o el plazo. La decisión es de una persona.

## Cuadro comparativo

| Oferta | Potencia declarada | Requisito ≥ 1.200 kW COP | Precio declarado | Precio USD | Entrega | Garantía |
|---|---|---|---|---|---|---|
| A | 1.200 kW COP | **Cumple** | USD 185.000 | 185.000 | 21 días | 12 meses |
| C | 1.250 kW COP | **Cumple** | EUR 170.000 | 187.000 (1) | 35 días | *falta* |
| B | 1.500 kVA PRP | **No comparable** | USD 160.000 | 160.000 | 14 días | *falta* |
| A2 | *duplicado de A* | | | | | |

(1) C: EUR 170.000 × 1,10 = USD 187.000.  

Las ofertas que cumplen van primero, ordenadas por precio. El orden no es una adjudicación: plazo y garantía se muestran para que los pese una persona.

## Potencia: qué se compara y qué no

Una potencia se compara con el requisito solo si está en la misma unidad (kW) y en el mismo régimen (COP, ISO 8528-1). Se aceptan conversiones exactas, como MW a kW. No se convierte entre kVA y kW (hace falta el factor de potencia) ni entre regímenes (la potencia de cada régimen la fija el fabricante para cada equipo).

- **A**: **Cumple**. 1.200 kW COP ≥ 1.200 kW COP
- **C**: **Cumple**. 1.250 kW COP ≥ 1.200 kW COP
- **B**: **No comparable**. «1.500 kVA PRP». kVA es potencia aparente y kW es potencia activa; pasar de una a otra exige el factor de potencia, que la oferta no declara. El régimen PRP no es COP; la potencia COP la fija el fabricante para cada equipo y no se deriva de la PRP.

## Sensibilidad al tipo de cambio

- Con 1 EUR = 1,10 USD, C cuesta USD 2.000 más que A. C pasaría a ser más barata si 1 EUR < 1,0882 USD.

El tipo de cambio es un supuesto del caso. Con una tasa real y fechada conviene volver a correr la comparación.

## Duplicados y avisos

- `cotizaciones/A2.txt` es copia byte a byte de `cotizaciones/A.txt` (SHA-256 `b7acc7a4aace…`). Excluida de la comparación.

## Faltantes y consultas al proveedor

| Oferta | Campo | Situación | Borrador |
|---|---|---|---|
| C | garantía | no aparece en el documento | [consulta_C.md](borradores/consulta_C.md) |
| B | potencia | no comparable | [consulta_B.md](borradores/consulta_B.md) |
| B | garantía | no aparece en el documento | [consulta_B.md](borradores/consulta_B.md) |

Los borradores no se envían: una persona los revisa, los edita y los envía por el canal habitual.

## Opciones para decidir

1. **Avanzar con A**: cumple el requisito; menor precio entre las que cumplen; entrega en 21 días; datos completos.
2. **Avanzar con C**: cumple el requisito; USD 2.000 más cara que A; entrega en 35 días; falta garantía.
3. **Esperar la respuesta de B**: hoy no se puede saber si cumple. Si confirma al menos 1.200 kW COP, sería más barata que A (USD 25.000 menos) y entregaría antes (14 días contra 21 días).

La adjudicación la decide una persona. Para dejar constancia de lo que se haga con cada borrador:

```bash
PYTHONPATH=src python3 -m cotizaciones revisar --salida <carpeta> --borrador consulta_B.md --decision aprobar --por "Nombre"
```

## Trazabilidad: cada dato con su fuente

Ubicación: `archivo:línea:columna_inicial-columna_final`. El texto se copia tal cual del documento.

| Oferta | Campo | Valor normalizado | Texto en la fuente | Ubicación | Notas |
|---|---|---|---|---|---|
| A | proveedor | A | «Proveedor A» | `cotizaciones/A.txt:3:12-22` |  |
| A | proveedor | A | «Proveedor A» | `cotizaciones/A.txt:17:1-11` |  |
| A | potencia | 1200 kW COP | «1.200 kW COP» | `cotizaciones/A.txt:11:11-22` | «1.200» se leyó como 1200 (punto como separador de miles, no decimal) |
| A | precio | 185000 USD | «USD 185.000» | `cotizaciones/A.txt:12:15-25` | «185.000» se leyó como 185000 (punto como separador de miles, no decimal) |
| A | plazo de entrega | 21 días | «21 días» | `cotizaciones/A.txt:13:19-25` |  |
| A | garantía | 12 meses | «12 meses» | `cotizaciones/A.txt:14:11-18` |  |
| C | proveedor | C | «Proveedor C» | `cotizaciones/C.txt:4:1-11` |  |
| C | proveedor | C | «Proveedor C» | `cotizaciones/C.txt:11:1-11` |  |
| C | potencia | 1250 kW COP | «1.250 kW COP» | `cotizaciones/C.txt:7:60-71` | «1.250» se leyó como 1250 (punto como separador de miles, no decimal) |
| C | precio | 170000 EUR | «EUR 170.000» | `cotizaciones/C.txt:8:19-29` | «170.000» se leyó como 170000 (punto como separador de miles, no decimal) |
| C | plazo de entrega | 35 días | «35 días» | `cotizaciones/C.txt:8:50-56` |  |
| C | garantía | *falta* | *no aparece en el documento* | | |
| B | proveedor | B | «PROVEEDOR B» | `cotizaciones/B.txt:3:1-11` |  |
| B | potencia | 1500 kVA PRP | «1.500 kVA PRP» | `cotizaciones/B.txt:9:37-49` | «1.500» se leyó como 1500 (punto como separador de miles, no decimal) |
| B | precio | 160000 USD | «USD 160.000» | `cotizaciones/B.txt:10:37-47` | «160.000» se leyó como 160000 (punto como separador de miles, no decimal) |
| B | plazo de entrega | 14 días | «14 días» | `cotizaciones/B.txt:11:37-43` |  |
| B | garantía | *falta* | *no aparece en el documento* | | |

## Supuestos y límites

- Tipo de cambio: 1 EUR = 1,10 USD, fuente: supuesto ficticio del enunciado. No se consulta ninguna fuente externa.
- Precio, plazo y garantía se comparan tal como los declara cada proveedor. Si un importe dice «+ IVA» o «IVA incluido», se muestra junto al precio; el sistema no calcula impuestos ni evalúa el lugar de entrega.
- Dos plazos se comparan solo si tienen el mismo calificador (hábiles, corridos o sin indicar).
- Solo se convierte lo que es identidad matemática (MW a kW, semanas a días, años a meses) y la moneda con la tasa dada. Nunca kVA a kW ni un régimen a otro.
- Ante datos en conflicto el sistema no elige: marca el campo y lo pregunta.

## Registro y costo

- `decisiones.jsonl`: 29 decisiones del sistema, cada una con regla, motivo y evidencia.
- `datos.json` y `comparacion.csv`: exportación de los datos extraídos y de la comparación.
- Costo de esta corrida: USD 0. El extractor por reglas no llama a ningún servicio externo.
