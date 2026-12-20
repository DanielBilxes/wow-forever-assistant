# Arnés de la fábrica (`wow-forever-factory`)

La implementación ejecutable vive en `src/wow_forever_factory/harness/` y actúa
como puerta única (`Harness.run(node, state)`) para rutas, política, cuarentena,
presupuesto y traza.

## Módulos activos

- `paths.py`: resolutor de rutas sandbox, bloqueo de escapes, `INPUT/` sellado,
  restricción de escritura en `MEMORY/` y `FACTORY/` solo lectura durante
  corridas de proyecto (`TC-F-02`, `TC-F-09`, `TC-F-15`).
- `policy.py`: `PolicyEngine` en modo *default-deny* e intersección de
  permisos entre herramientas registradas, agente y skill (`TC-F-03`, `TC-F-06`).
- `taint.py`: detección y cuarentena de instrucciones incrustadas con aviso
  `archivo:línea` (`TC-F-13`).
- `budget.py`: verificación de presupuesto antes de gastar, `cache_hit_ratio`
  y handoff parcial reanudable (`TC-F-12`).
- `trace.py`: traza JSONL append-only con redacción de RUT/correos y
  comprobación cruzada informe-traza (`TC-F-08`, `TC-F-10`).
- `runner.py`: puerta única `Harness.run(node, state)` con límite de tamaño de
  respuesta (`truncate_and_flag`) y conversión de excepciones en error como dato
  (`TC-F-07`, `TC-F-08`).
