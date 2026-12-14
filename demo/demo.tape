# Guion de la demo. Grabar desde la raíz del repo con: make gif   (requiere vhs y jq)
Output demo/demo.gif

Set Shell "bash"
Set FontSize 15
Set Width 1480
Set Height 520
Set Padding 18
Set Theme "Catppuccin Mocha"
Set TypingSpeed 28ms

Hide
Type "export PYTHONPATH=src PS1='$ ' && rm -rf salida && clear"
Enter
Show

Type "# Caso ficticio: 4 cotizaciones (A, A2, B, C), requisito >= 1.200 kW COP"
Enter
Sleep 600ms
Type "python3 -m cotizaciones comparar"
Enter
Sleep 7s

Type "clear"
Enter
Type "# Reporte: opciones para decidir. El sistema ordena y sugiere; adjudica una persona."
Enter
Sleep 600ms
Type "sed -n '/^## Opciones/,/^3\./p' salida/reporte.md | fold -s -w 140"
Enter
Sleep 8s

Type "clear"
Enter
Type "# Borrador para B: pregunta por la potencia en kW COP y por la garantía. No se envía."
Enter
Sleep 600ms
Type "sed -n '3,5p;/^Estimados/,/^2\./p' salida/borradores/consulta_B.md | fold -s -w 140"
Enter
Sleep 9s

Type "clear"
Enter
Type "# Una persona revisa el borrador; la decisión queda atada al SHA-256 del texto que leyó"
Enter
Sleep 600ms
Type `python3 -m cotizaciones revisar --borrador consulta_B.md --decision aprobar --por "Compras"`
Enter
Sleep 2s
Type "jq -c '{decision, por, sha256_borrador, actor}' salida/registro_humano.jsonl"
Enter
Sleep 6s

Type "clear"
Enter
Type "# Registro del sistema: cada decisión con su regla, su motivo y su evidencia"
Enter
Sleep 600ms
Type `grep -E '"(DUP-01|CMP-03|MON-01|ORD-02)"' salida/decisiones.jsonl | jq -c '{regla, sujeto, resultado, evidencia}'`
Enter
Sleep 7s

Type "clear"
Enter
Type "# Evaluación: 11 documentos (8 propios + los 3 del caso), incluida una inyección de instrucciones"
Enter
Sleep 600ms
Type "python3 -m cotizaciones evaluar"
Enter
Sleep 5s
