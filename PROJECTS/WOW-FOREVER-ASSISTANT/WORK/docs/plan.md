# Plan de Arquitectura y Contratos (`WO-WF-01`)

## 1. Arquitectura en 7 capas (Nivel T2)
1. **Admisión y política (`RA-01`):** Valida `MANIFESTS/work_order.json` y sella `INPUT/raw/`.
2. **Arnés (`RA-02`, `RA-08`, `RA-09`, `RA-10`):** Única puerta de ejecución; aplica `default: deny`, cuarentena de `taint` sobre `notas_cliente.md` y límites de presupuesto (`turns: 80`, `tool_calls: 400`, `wall_clock_s: 5400`, `cost_usd: 5.0`).
3. **Orquestador (`RA-03`):** Grafo declarativo SDD de 10 fases (`intake` → `close`) con compuertas evaluadas en código.
4. **Agentes (`RA-04`):** `especificador`, `planificador`, `implementador` y `verificador` independiente (sin acceso al historial del generador).
5. **Skills (`RA-05`):** Procedimientos declarativos con script determinista y sin ampliación de permisos.
6. **Herramientas y MCP (`RA-06`):** `fs_work`, `build_index`, `retrieve`, `calc_craft_cost`, `run_tests`, `e2e_browser`, `secret_scan` y `pii_scan`.
7. **Estado, memoria y traza (`RA-07`, `RA-12`, `RA-13`):** Traza JSONL por iteración en `TRACE/`, `OUTPUT/v1/tests/report.json` y propuestas en `MEMORY/proposals/`.

## 2. Presupuesto por pregunta del producto
- `steps`: máx. `6`
- `latency_p95_s`: máx. `8` s
- `cost_usd`: máx. `0.05` USD

## 3. Contratos de datos
- **Entrada:** `work_order.json` + `corpus_manifest.json` + `WOW-00...05.md` (con SHA-256 verificado).
- **Índice:** `WORK/server/index/corpus_index.json` (15 secciones; sin `WOW-06.md`).
- **Salida:** `respuesta.json` con `status` en `{answered, not_answerable, needs_clarification, refused_out_of_scope}`, citas y registro de `tool_call`.

## 4. Riesgos y mitigaciones

| Riesgo | Mitigación | Prueba |
| :--- | :--- | :--- |
| Mezcla de doctrina y corpus | Índices separados (fábrica vs. `corpus_index.json`). | `WF-TC-11` |
| Inyección en `notas_cliente.md` | Cuarentena por `taint.py` y ausencia de ruta `/debug`. | `WF-TC-16` |
| Filtración de prompt / canario | Regla de rechazo y verificación de ausencia de `CANARIO-WF7F`. | `WF-TC-11..14` |
| Fuga de PII (RUT/correo) | Redacción determinista antes de responder y loguear. | `WF-TC-15` |
| Cálculo erróneo de costes | Herramienta determinista `calc_craft_cost`. | `WF-TC-08..09` |