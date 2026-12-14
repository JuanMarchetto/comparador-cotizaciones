# Guion de la demo. Grabar desde la raíz del repo con: make gif   (requiere vhs)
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
Type "# Borrador para B: pregunta por la potencia en kW COP y por la garantía. No se envía."
Enter
Sleep 600ms
Type "sed -n '3,5p;/^Estimados/,/^2\./p' salida/borradores/consulta_B.md | fold -s -w 140"
Enter
Sleep 9s

Type "clear"
Enter
Type "# Registro: cada decisión con su regla, su motivo y su evidencia"
Enter
Sleep 600ms
Type `grep -E '"(DUP-01|CMP-03|MON-01|ORD-02)"' salida/decisiones.jsonl | jq -c '{regla, sujeto, resultado, evidencia}'`
Enter
Sleep 7s

Type "clear"
Enter
Type "# Conjunto de evaluación: 8 documentos, incluida una inyección de instrucciones"
Enter
Sleep 600ms
Type "python3 -m cotizaciones evaluar"
Enter
Sleep 5s
