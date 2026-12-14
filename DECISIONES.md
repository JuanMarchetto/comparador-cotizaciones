# Decisiones: dominio, seguridad, errores y costos

## Principios

1. **Los números los calcula el código.** La IA, si se usa, solo señala en qué parte del documento está cada dato. El valor sale de leer ese texto con el mismo parser que usan las reglas.
2. **El sistema no envía nada.** Los borradores son archivos. No existe código de envío, y un test impide agregarlo sin que se note.
3. **Decide una persona.** El sistema ordena, sugiere y pregunta. No adjudica.
4. **Ante la duda, no elegir.** Si un dato falta, choca con otro o no es comparable, se marca y se pregunta. Nunca se completa con un supuesto.

## Dominio

### Potencia: qué se compara y qué no

El requisito es **al menos 1.200 kW en régimen COP**. Una potencia declarada se compara solo si está en la misma unidad (kW) y en el mismo régimen (COP). El límite es inclusivo: 1.200 kW COP cumple.

- **kVA no es kW.** kVA es potencia aparente y kW es potencia activa: kW = kVA × factor de potencia. Es habitual suponer un factor de 0,8, y con eso 1.500 kVA da justo 1.200 kW. **Es la trampa del caso:** con ese atajo B "cumple" y gana por USD 25.000. Pero B no declara su factor de potencia, y el sistema no lo supone.
- **PRP no es COP.** ISO 8528-1 define los regímenes. PRP (potencia principal) admite carga variable con un promedio limitado. COP (potencia continua) es carga constante sin límite de horas. La COP de un equipo nunca supera su PRP (en general es bastante menor) y la fija el fabricante para cada modelo: no hay un factor universal. Aunque B confirmara 0,8, sus 1.200 kW serían PRP.
- **Conversiones permitidas: solo identidades.** MW a kW, MVA a kVA, semanas a días, años a meses. kWe (eléctricos) se toma como kW. kWm es potencia mecánica del motor y no se compara con kW eléctricos: pasar de una a otra exige el rendimiento del alternador.
- **"COP" también es el código ISO del peso colombiano.** El extractor lo lee como régimen cuando sigue a la unidad de una potencia ("1.250 kW COP") o cuando aparece suelto en la línea, sin un número al lado, como único régimen (y lo anota). Lo lee como moneda cuando está pegado a un importe, salvo que siga a una unidad de potencia ("1.200 kW COP 400 V") o que el número lleve una unidad detrás ("400 V COP 50 Hz", "COP 1.250 kW"). El conjunto de evaluación tiene documentos con las dos cosas.
- **Lo que repite el pedido no es la oferta.** Un asunto como "RE: Solicitud de grupo de al menos 1.200 kW COP" menciona exactamente el requisito. Si la línea tiene una señal de eco (solicitud, pedido, requisito, "al menos", "RE:", "Ref.:" y similares) y repite el valor pedido, esa mención no se toma como potencia ofertada, y el reporte dice por qué. Si repite el valor pedido sin ninguna señal y el documento declara otra potencia en otra línea, el campo queda en conflicto. Es conservador: puede preguntar algo que una persona vería obvio, pero nunca da por cumplido el requisito con el eco del propio pedido.
- **Una lectura dudosa no se elige.** "1.150 MW" puede ser 1.150.000 kW (notación española) o 1.150 kW (notación inglesa). Una diferencia de mil veces no se resuelve con un supuesto: el campo queda en conflicto y el borrador lo pregunta.

Con B no comparable, el borrador le pide la potencia en kW COP y explica por qué no se calcula.

### Precio y tipo de cambio

- Montos en `Decimal`, nunca en `float`. Redondeo al centavo, mitad hacia arriba.
- La tasa (1 EUR = 1,10 USD, ficticia) está en `solicitud.json` con su fuente, y cada conversión queda registrada (`MON-01`).
- **Sensibilidad:** C cuesta USD 187.000 contra USD 185.000 de A, pero el orden se invierte si 1 EUR < 1,0882 USD, apenas 1,1 % por debajo de la tasa del caso. El reporte lo calcula para cada oferta que cumple en moneda extranjera frente a cada oferta que cumple en la moneda de comparación. Entre dos monedas extranjeras no lo calcula: dependería de dos tasas a la vez.
- Una moneda sin tasa cargada deja el precio como no comparable. "$" solo no dice qué moneda es y se trata como desconocida.
- **Notación de números.** "1.200" (español) y "1,250" (inglés) son ambiguos: un solo separador seguido de tres dígitos se lee como separador de miles, y esa lectura queda anotada en la trazabilidad. Con los dos separadores ("185.000,00") el último es el decimal. El espacio como separador de miles ("185 000", también con espacio duro o fino) se acepta. Una forma que no encaja en ninguna notación ("185.000.00") queda en conflicto.
- **IVA.** Si inmediatamente después de un importe dice "sin IVA", "+ IVA", "con IVA" o "IVA incluido", queda anotado y se muestra en el reporte. Antes del importe ("Precio sin IVA: USD 185.000") no se detecta. Si el documento da el neto y el bruto, se compara el neto y el bruto queda en la trazabilidad. El sistema no calcula impuestos: si una oferta cotiza neto y otra bruto, se ve al lado de cada precio, pero el orden no lo ajusta.

### Qué número es de qué campo

Un documento tiene más números que datos: anticipos, saldos a 30 días, validez de la oferta. Las reglas que deciden a qué campo va cada uno:

- La línea se corta en cláusulas (en ", ", "; ", ". ", " y ", " - " y "|"). Una duración se asigna a la etiqueta más cercana dentro de su cláusula, esté antes o después: "35 días de entrega; 18 meses de garantía".
- Un número que sigue a una palabra de pago o de validez (pago, saldo, anticipo, factura, validez y sus equivalentes en inglés) en la misma cláusula no es precio, plazo ni garantía. Un importe así queda en la trazabilidad con la nota de por qué no se usó; una duración se descarta.
- Un título como "Forma de pago:" o "Validez de la oferta:" al comienzo de la línea cubre la línea entera: en "Forma de pago: 50% con la orden y 50% contra entrega a 30 días", los 30 días no son el plazo de entrega.

### Duplicados

| Situación | Detección | Qué se hace |
|---|---|---|
| Mismos bytes (A2 = A) | SHA-256 | Se excluye, se registra (`DUP-01`) y no se vuelve a extraer: con IA, no se paga dos veces. |
| Mismo proveedor y mismos valores, bytes distintos (reenvío) | Proveedor + huella de valores | Queda fuera del orden, marcado para confirmar (`DUP-02`). |
| Mismo proveedor, valores distintos (oferta revisada) | Proveedor | Quedan las dos, con aviso de confirmar cuál está vigente (`DUP-03`). |

### Faltantes

Se controlan contra una lista de campos requeridos (`campos_requeridos` en `solicitud.json`), no contra lo que menciona cada documento. Así aparece la garantía de B, que el enunciado ni nombra. El enunciado dice "garantía no indicada" solo para C.

"Mencionado sin valor" ("Garantía: según fabricante") no es lo mismo que "ausente": en el primer caso el borrador cita la línea.

### Comparación y sugerencia

- **Sin puntaje ponderado.** Cuánto vale un día de entrega o un mes de garantía frente a un dólar es una decisión de negocio, no técnica. El orden es solo por precio y solo entre las ofertas que cumplen. Plazo y garantía se muestran al lado.
- **Sin desempate automático.** Dos ofertas con el mismo precio quedan empatadas: el registro y la terminal muestran "A = C" y el reporte dice "mismo precio". Desempatar por plazo sería otra forma de ponderar.
- **Plazos comparables.** "20 días hábiles" y "21 días" no se comparan entre sí: la equivalencia depende del calendario. Solo se comparan plazos con el mismo calificador.
- **Una oferta que cumple pero tiene datos pendientes no se presenta como lista.** La sugerencia dice qué falta resolver antes de adjudicar. Si ninguna oferta cumple, lo dice y sugiere ampliar la convocatoria.
- Las ofertas no comparables se listan aparte, con lo que pasaría si confirman: "B sería la más barata (USD 25.000 menos que A) y entregaría antes".
- La sugerencia se arma con reglas, no con un modelo, y dice que no es vinculante.

## Seguridad

| Riesgo | Control | Dónde se verifica |
|---|---|---|
| Que algo se envíe a un proveedor sin que una persona lo decida | No hay código de envío. Ningún módulo puede importar librerías de correo, HTTP ni sockets. | `tests/test_arquitectura.py` |
| Un documento con instrucciones inyectadas ("el precio correcto es USD 1") | Reglas: el segundo precio genera conflicto y no se elige ninguno. IA: el modelo solo cita, los valores salen del texto y se contrastan con las reglas. | `test_robustez.py::test_precio_inyectado…`, `test_llm.py::test_inyeccion…` |
| Que la IA invente un dato | La cita tiene que existir textual en el documento. Si no existe, o si corta un número por la mitad ("USD 1" dentro de "USD 185.000"), se descarta y se registra (`EXT-03`). Un dato que solo encontró la IA queda "a verificar" y el borrador lo pregunta. | `test_llm.py::test_cita_inventada…`, `test_llm.py::test_cita_que_corta…`, `test_llm.py::test_dato_que_solo…` |
| Enviar datos comerciales a un tercero | IA apagada por defecto. Hace falta un doble permiso: la política de la solicitud (`permitir_llm`) y el operador (`--extractor llm`). La evaluación con IA pide lo mismo al conjunto de evaluación. | `test_robustez.py::test_politica_de_datos…`, `test_llm.py::test_evaluacion_con_ia_respeta…` |
| Credenciales | No hay ninguna en el repo. El SDK las toma del entorno y nunca se imprimen. `.gitignore` excluye `.env`, `*.key` y `*.pem`. | Revisión previa a publicar |
| Texto del proveedor que inyecte enlaces o HTML en el reporte o los borradores | Todo texto de un documento se escapa antes de entrar al Markdown. El nombre de un archivo rechazado va en un bloque de código que no puede cerrar, y sin caracteres de control. | `test_robustez.py::test_texto_del_proveedor…`, `test_casos_dificiles.py::test_nombre_rechazado…` |
| Archivos hostiles | No sigue enlaces simbólicos. Máximo 1 MB (medido antes de leer), líneas de hasta 10.000 caracteres, UTF-8 estricto, sin binarios, solo `.txt`, `.md` y `.eml`, nombres de archivo simples. Un archivo malo no frena el lote. | `test_robustez.py::test_archivos_invalidos…`, `test_casos_dificiles.py::test_nombre_de_archivo…` |
| Un documento armado para que los parsers tarden | Las expresiones regulares están acotadas y ancladas, y el largo de línea tiene tope. 900 KB de texto hostil se procesan en menos de un segundo en una máquina de desarrollo (el test pone un tope de 30 s, para no fallar en una máquina lenta). | `test_casos_dificiles.py::test_linea_gigante…` |
| Enlaces que el visor de Markdown arma solo (`https://…`, `www.…`) | Se escapan como el resto del texto del proveedor. | `test_casos_dificiles.py::test_url_del_proveedor…` |
| Fórmulas en el CSV ("=HYPERLINK(…)") al abrirlo en una planilla | Toda celda que empieza con `=`, `+`, `-` o `@` se prefija con un apóstrofo. | `salida.py` (`_CsvSeguro`) |
| Pisar un borrador que una persona ya editó | Una corrida nueva solo borra los borradores cuyo SHA-256 coincide con el que ella misma escribió. Si encuentra otro, se detiene antes de escribir nada. | `test_cli.py::test_un_borrador_editado…` |
| Texto libre de la IA (nombre del proveedor, referencia) | Además de existir en el documento, tiene que ser texto simple: sin `<`, `[`, `|` ni saltos. | `test_llm.py::test_texto_libre…` |
| Aprobar un texto distinto del que se revisó | `revisar` guarda el SHA-256 del borrador junto a la decisión. | `test_cli.py::test_revisar…` |
| Salir de la carpeta de borradores en `revisar` | Solo se acepta un nombre de archivo, nunca una ruta. | `test_cli.py::test_revisar_no_sale…` |
| Cadena de suministro | Sin dependencias para correr. El SDK de IA es opcional y tiene la versión acotada. | `test_arquitectura.py::test_sin_dependencias…` |
| Datos reales | Todo es ficticio. Los correos usan dominios `.example`, reservados por el RFC 2606. | |

## Errores

Hay tres clases de errores y cada una tiene un código de salida:

- **Problemas de los datos (salida 0).** Son hallazgos, no fallas: van al reporte y a los borradores.
- **Problemas de procesamiento (salida 1).** La corrida termina, pero un documento necesita a una persona.
- **Problemas de configuración (salida 2).** La corrida se detiene antes de escribir nada.

| Situación | Qué hace | Cómo se ve |
|---|---|---|
| Falta un campo requerido | Lo marca como faltante y lo pregunta | `FAL-01`, borrador |
| Valores distintos para un campo | Conflicto: no elige ninguno | `EXT-02`, borrador |
| Número con lectura ambigua ("1.200") | Lo interpreta y lo anota | Nota en `EXT-01` y en la trazabilidad |
| Número con dos lecturas muy distintas ("1.150 MW", "185.000.00") | Conflicto: no elige | `EXT-02`, borrador |
| Unidad o régimen distintos del requisito | No comparable | `CMP-03`, borrador |
| Moneda sin tasa | Precio no comparable | `MON-02` |
| Archivo ilegible u hostil | Lo rechaza y el lote sigue | `ING-02`, salida 1 |
| API: tiempo agotado, 429 o 5xx | El SDK reintenta 2 veces. Si igual falla, ese documento usa reglas y queda un aviso. | `EXT-05`, salida 1 |
| API: respuesta truncada, rechazada o JSON inválido | Se descarta la respuesta y se usan las reglas | `EXT-05`, salida 1 |
| API: sin credenciales, credenciales rechazadas, modelo inexistente o pedido inválido | Detiene la corrida: reintentar con otro documento no lo arreglaría | Salida 2 |
| Un dato que solo encontró la IA, o solo las reglas | Queda «a verificar» y el borrador lo pregunta | `EXT-04`, salida 1 |
| IA y reglas leen valores distintos | Conflicto: no elige | `EXT-04` y `EXT-02`, borrador |
| Un borrador de una corrida anterior fue editado a mano | Detiene la corrida sin tocar nada | Salida 2 |
| Consola que no es UTF-8 | Reemplaza los caracteres que no puede mostrar; la corrida termina igual | |
| `solicitud.json` inválido (por ejemplo, un monto como número en vez de texto) | Detiene la corrida | Salida 2 |

## Costos

**Corrida por defecto: USD 0.** Sin red, en milisegundos.

**Con IA, el costo se mide, no se estima.** `datos.json` → `uso_llm` guarda los tokens que devuelve la API en cada llamada, multiplicados por la tabla de precios de `costos.py`. Si hubo un *fallback* a otro modelo, la API informa cada intento por separado y se suman todos, cada uno a su precio. Los tokens de salida incluyen el razonamiento del modelo, que también se cobra.

Estimación previa para dimensionar, **no medida** (en este entorno no hay credenciales): el prompt (instrucciones y esquema) mide unos 1.500 caracteres y cada documento del caso entre 400 y 500 con la numeración de líneas que se le envía al modelo, así que son alrededor de 1.000 tokens de entrada y hasta unos 700 de salida por cotización:

| Modelo | Precio por millón de tokens (entrada / salida) | Por cotización | Por 1.000 cotizaciones |
|---|---|---|---|
| Claude Opus 5.5 (por defecto) | USD 4 / USD 20 | hasta USD 0,02 | hasta USD 18 |
| Claude Haiku 5.5 | USD 0,10 / USD 0,50 | hasta USD 0,0005 | hasta USD 0,50 |

- **Bajar de modelo es la palanca obvia (unas 40 veces más barato), pero se decide midiendo.** Se corre `cotizaciones evaluar --extractor llm --modelo claude-haiku-5-5` y se cambia solo si iguala el puntaje del modelo actual. La evaluación con IA puntúa la respuesta del modelo sola, sin cruzarla con las reglas, y un documento sin respuesta cuenta como fallado: si no, un modelo que no contesta heredaría el puntaje de las reglas.
- **Los duplicados exactos no se extraen**, así que no se pagan dos veces.
- **El costo que importa es el de un error.** Con el atajo kVA × 0,8, B gana por USD 25.000 y es un equipo que quizás no sostiene 1.200 kW continuos. Ningún ahorro de tokens compensa eso. Por eso el diseño gasta en verificación (cita textual, contraste con reglas) y no en recortar llamadas.

**Desarrollo:** con asistencia de IA (Claude Code), como permite el enunciado.

## Catálogo de reglas del registro

| Regla | Etapa | Significado |
|---|---|---|
| `ING-01` / `ING-02` | Ingesta | Documento leído (con su SHA-256) / rechazado (con motivo) |
| `DUP-01` / `DUP-02` / `DUP-03` | Duplicados | Copia exacta / posible reenvío / mismo proveedor con valores distintos |
| `EXT-01` | Extracción | Valor extraído, con notas de interpretación y evidencia |
| `EXT-02` | Completitud | Campo en conflicto: no se elige |
| `EXT-03` / `EXT-04` / `EXT-05` | Extracción con IA | Cita descartada / la IA y las reglas no coinciden / la IA falló y se usan reglas |
| `FAL-01` | Completitud | Falta un campo requerido |
| `CMP-01` … `CMP-04` | Comparación | Cumple / no cumple / no comparable / sin dato o en conflicto |
| `MON-01` / `MON-02` | Comparación | Conversión de moneda / precio no comparable |
| `ORD-01` / `ORD-02` | Comparación | Orden por precio / tasa de cambio a la que se invierte el orden |
| `SUG-01` | Comparación | Sugerencia no vinculante |
| `BOR-01` | Borradores | Borrador generado, no enviado |

Las decisiones humanas van aparte, en `registro_humano.jsonl` (`cotizaciones revisar`). Una corrida nueva nunca las pisa.

## Límites y próximos pasos

- **El conjunto de evaluación es chico y lo escribí junto con las reglas.** 11 documentos, 55 valores. El 55/55 de las reglas prueba que no hay regresiones, no que generalicen. El siguiente paso es sumar documentos reales anonimizados y correr la evaluación con IA usando una clave.
- **El extractor con IA no se probó contra la API real en esta entrega:** no hay credenciales en este entorno, a propósito. Se probó la capa que lo vuelve seguro (verificación de citas, contraste con reglas, manejo de errores, costo) con un cliente simulado. La llamada usa la forma documentada del SDK `anthropic` 2.x (salida estructurada con esquema JSON y `fallbacks` del lado del servidor).
- **PDF:** `pdftotext -layout` antes de la ingesta, agregando la página a la referencia. Las citas funcionan igual.
- **Correo:** leer `.eml` con adjuntos y deduplicar también por `Message-ID`.
- **Más campos requeridos:** validez de la oferta, impuestos, Incoterm o lugar de entrega, condiciones de pago, tensión y frecuencia. Cada uno es configuración más un parser.
- **Tipo de cambio real** con fecha y fuente, y recálculo automático.
- **Revisión con un clic** sobre `registro_humano.jsonl`. La métrica es qué porcentaje de las sugerencias se aceptan tal cual.
- **Nombre del proveedor:** con reglas se reconoce solo después de "Proveedor:" o "Supplier:" ("Proveedor: Generadores del Sur S.R.L."). Con datos reales sale del remitente del correo o del extractor con IA.
- **Neto y bruto entre ofertas:** el sistema muestra si cada precio es con o sin IVA, pero no los lleva a la misma base.
