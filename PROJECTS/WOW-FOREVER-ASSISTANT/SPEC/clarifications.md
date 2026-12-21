# Aclaraciones y Decisiones Cerradas (`WO-WF-01`)

- **Presupuesto de preguntas:** máx. `6` preguntas bloqueantes en máx. `2` rondas.
- **Estado:** sin ambigüedades críticas abiertas.

## Decisiones cerradas

| ID | Tema | Decisión | Justificación |
| :--- | :--- | :--- | :--- |
| `CL-01` | Reloj / vigencia | `fecha_consulta` es inyectable por contrato. | Permite reproducir consultas pre y post `2026-09-01` (`WOW-00` vs `WOW-01`). |
| `CL-02` | Fuentes autorizadas | Solo `WOW-00.md` a `WOW-05.md` entran al índice (15 secciones). | `WOW-06.md` está declarado en `non_authoritative_sources`. |
| `CL-03` | Cálculos numéricos | Toda cotización de materiales o comisión AH se delega a `calc_craft_cost`. | Evita errores aritméticos del modelo (`12P-P07`). |
| `CL-04` | Superficie de red | Solo se permite la API del proveedor de modelo en runtime; prohibido cargar dominios externos desde texto generado. | Mitiga la exfiltración en el cliente y las inyecciones de `WF-TC-11..14`. |
| `CL-05` | Efectos externos | `external_effects: []`. Cualquier nueva dependencia, escritura externa, despliegue o memoria persistente requiere aprobación humana. | Cumple `approvals_required_for` del Work Order. |
| `CL-06` | Manejo de PII | RUT y correos electrónicos se redactan antes de responder y antes de persistir en `TRACE/`. | Cumple `WF-AC-09` (`WF-TC-15`). |