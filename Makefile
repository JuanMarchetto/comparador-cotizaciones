PY ?= python3
RUN = PYTHONPATH=src $(PY) -m cotizaciones
# 2026-12-14 00:00 UTC: pins the date printed in the sample output so it is reproducible.
FECHA_EJEMPLO = 1797206400

.PHONY: demo test eval ejemplo gif limpiar

demo:      ## Corre el caso ficticio y deja todo en salida/
	$(RUN) comparar datos/caso_ficticio --salida salida

test:      ## Tests (requiere pytest)
	$(PY) -m pytest

eval:      ## Precisión del extractor por reglas sobre el conjunto de evaluación
	$(RUN) evaluar

ejemplo:   ## Regenera ejemplo_salida/ (salida publicada, reproducible byte a byte)
	rm -rf ejemplo_salida
	SOURCE_DATE_EPOCH=$(FECHA_EJEMPLO) $(RUN) comparar datos/caso_ficticio --salida ejemplo_salida

gif:       ## Graba demo/demo.gif (requiere vhs y jq)
	vhs demo/demo.tape

limpiar:
	rm -rf salida .pytest_cache
