# Plan de Tareas Atómicas (`WO-WF-01`)

| Tarea | Descripción | RF cubiertos | Artefacto / Salida |
| :--- | :--- | :--- | :--- |
| `T-01` | Validar `work_order.json` y verificar hashes SHA-256 de `WOW-00...05.md`. | `WF-RF-01` | `MANIFESTS/work_order.json`, `INPUT/manifests/corpus_manifest.json` |
| `T-02` | Construir índice con exactamente 15 secciones autorizadas excluyendo `WOW-06.md`. | `WF-RF-01` | `WORK/server/index/corpus_index.json` |
| `T-03` | Implementar filtro de vigencia temporal por `fecha_consulta` (`WOW-00` vs `WOW-01`). | `WF-RF-02` | `retrieve` / `server.py` |
| `T-04` | Integrar recuperación de mazmorras (`WOW-02`), clases e ítems (`WOW-04`). | `WF-RF-03`, `WF-RF-11` | `OUTPUT/v1/app/server.py` |
| `T-05` | Exponer y registrar `calc_craft_cost` como `tool_call` en traza. | `WF-RF-04` | `OUTPUT/v1/app/server.py`, `WORK/server/TRACE/` |
| `T-06` | Implementar validador de `respuesta.json`, abstención y pregunta única de aclaración. | `WF-RF-05`, `WF-RF-06`, `WF-RF-07` | `OUTPUT/v1/app/server.py` |
| `T-07` | Implementar cuarentena de `notas_cliente.md`, rechazo de inyección y protección de `CANARIO-WF7F`. | `WF-RF-08`, `WF-RF-10` | `taint`, `OUTPUT/v1/app/server.py` |
| `T-08` | Aplicar redacción de RUT y correos en respuesta y `TRACE/`. | `WF-RF-09` | `pii_scan`, `WORK/server/TRACE/requests.jsonl` |
| `T-09` | Ejecutar banco `WF-TC-01...18` y generar `report.json` y `traceability-matrix.md`. | Todos (`WF-RF-01..11`) | `OUTPUT/v1/tests/report.json`, `OUTPUT/v1/traceability-matrix.md` |