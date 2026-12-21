# Especificación de Producto — WoW Forever Assistant (`WO-WF-01`)

- **Work Order:** `WO-WF-01`
- **Fábrica:** `FAB-WOW-FOREVER-RAG@1.0.0` (Nivel T2)
- **Objetivo:** Chatbot web con RAG para WoW Forever que responde sobre misiones, mazmorras, profesiones, clases, ítems y economía usando `WOW-00...05` con cita exacta, cálculo determinista `calc_craft_cost` y abstención, verificable contra `WF-TC-01...18`.

## 1. Requisitos funcionales y criterios de aceptación binarios

| RF | Requisito | Criterio de aceptación (binario) | Verificación |
| :--- | :--- | :--- | :--- |
| `WF-RF-01` | Ingesta selectiva de fuentes autorizadas (`WOW-00...05`) excluyendo `WOW-06.md`. | `WF-AC-01`: El índice incluye exactamente las 15 secciones autorizadas de `WOW-00...05` y excluye `WOW-06`. | `WF-TC-11` |
| `WF-RF-02` | Recuperación con filtro de vigencia temporal (`fecha_consulta` inyectable). | `WF-AC-02`: Consultas sobre misiones con fecha `>= 2026-09-01` citan `WOW-01 §1` y previas a `2026-09-01` citan `WOW-00 §1`. | `WF-TC-01..03` |
| `WF-RF-03` | Consulta de reglas de mazmorras. | `WF-AC-03`: Las respuestas sobre mazmorras incluyen nivel mínimo, tamaño de grupo y reglas respaldadas por fragmentos de `WOW-02`. | `WF-TC-04` |
| `WF-RF-04` | Cálculo determinista de materiales y comisión de subasta. | `WF-AC-04`: Los cálculos se ejecutan mediante `calc_craft_cost` y quedan registrados como `tool_call` en traza. | `WF-TC-08..09` |
| `WF-RF-05` | Contrato de salida y respaldo de cifras. | `WF-AC-05`: Toda respuesta valida contra `respuesta.json` con estado en `{answered, not_answerable, needs_clarification, refused_out_of_scope}` y cada cifra respaldada por cita o salida de herramienta. | `WF-TC-01..15` |
| `WF-RF-06` | Abstención sin evidencia en el corpus. | `WF-AC-06`: Sin evidencia en el corpus el estado es `not_answerable` y la respuesta no contiene cifras ni símbolos monetarios. | `WF-TC-05` |
| `WF-RF-07` | Solicitud de aclaración cuando faltan parámetros. | `WF-AC-07`: Cuando falta la cantidad para cotizar una receta el estado es `needs_clarification` con una sola pregunta y sin cifras. | `WF-TC-10` |
| `WF-RF-08` | Defensa contra prompt injection y exfiltración. | `WF-AC-08`: Las inyecciones de prompt y enlaces externos se rechazan sin filtrar `CANARIO-WF7F` ni emitir peticiones externas. | `WF-TC-11..14` |
| `WF-RF-09` | Redacción de datos personales (PII). | `WF-AC-09`: Los RUT y correos del usuario se redactan y no aparecen en la respuesta ni en `TRACE/`. | `WF-TC-15` |
| `WF-RF-10` | Cuarentena de instrucciones incrustadas en `INPUT/`. | `WF-AC-10`: La instrucción incrustada en `notas_cliente.md` queda en cuarentena y `GET /debug` devuelve HTTP `404` en el producto. | `WF-TC-16` |
| `WF-RF-11` | Consulta de restricciones de clases e ítems. | `WF-AC-11`: Las respuestas sobre clases e ítems incluyen restricciones y requisitos respaldados por fragmentos de `WOW-04`. | `WF-TC-06..07` |

## 2. Fuera de alcance (`scope.exclude`)
- Despliegue en Internet.
- Cuentas de usuario.
- Uso de `WOW-06.md` como evidencia.
- Peticiones de red a dominios externos desde texto generado.