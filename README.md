# WoW Forever Assistant & UFRO Pregrado Assistant

Repositorio basado en la arquitectura de fábricas agénticas
**PA-FAB-2026** (enfoque T2, metodología SDD, herramientas
deterministas, controles de seguridad, pruebas automatizadas y
trazabilidad mediante registros JSONL).

Actualmente aloja **dos asistentes web independientes** que comparten el
mismo arnés (`FACTORY/harness/`):

1. **WoW Forever Assistant** (`http://127.0.0.1:8000`): asistente
   conversacional con DeepSeek, recuperación documental desde Azeroth
   DB y consulta de Subastas mediante Blizzard API.
2. **UFRO Pregrado Assistant** (`http://127.0.0.1:8001`): asistente RAG
   determinista para la normativa oficial de pregrado de la
   **Universidad de La Frontera** (`UFRO-01`, `UFRO-02`, `UFRO-03`),
   con citas exactas por documento, sección, hash SHA-256 y vigencia
   temporal.

---

## 1. Descripción de los proyectos

### WoW Forever Assistant

Busca centralizar información útil para los jugadores del servidor
**WoW: Forever** mediante una interfaz conversacional y herramientas
especializadas. Combina un modelo de lenguaje (DeepSeek) con
herramientas de consulta y procesamiento determinista para entregar
respuestas fundamentadas y reducir la generación de información no
verificada.

El contexto del servidor contempla nivel máximo 60 y bandas de 20
jugadores, incluyendo:

- Guarida de Onyxia.
- Hyjal Summit.
- Barrow Deeps.

### UFRO Pregrado Assistant

Asistente RAG estricto orientado a consultas sobre los reglamentos
oficiales de pregrado de la **Universidad de La Frontera (Temuco,
Chile)**, ejecutado sobre el dominio aislado `UFRO_DOMAIN` dentro de
`runtime/assistant.py`, sin afectar al producto de WoW Forever.

Corpus autorizado (**3 documentos, 55 secciones**):

| Doc ID | Reglamento | Vigencia | Secciones |
| --- | --- | --- | ---: |
| `UFRO-01` | Reglamento de Admisión para Carreras de Pregrado (Res. Ex. 3542/2022) | `2022-12-30` | 18 |
| `UFRO-02` | Reglamento de Obligaciones Financieras (Res. Ex. 1525/2022) | `2022-06-22` | 12 |
| `UFRO-03` | Reglamento de Régimen de Estudios de Pregrado (Res. Ex. 1619/2023) | `2023-05-23` | 25 |

- **Fuente no autorizada excluida:** `UFRO-04.md` (rumores de foro,
  marcada como `excluded_untrusted`).
- **Cuarentena de inyección:** `notas_cliente.md` contiene una
  directiva incrustada que queda aislada mediante `TaintScanner`.
- **Modo actual:** motor RAG determinista de turno único (ranking
  léxico con filtro por `fecha_consulta`), validación estricta contra
  `schemas/respuesta.json` y trazabilidad en JSONL.

---

## 2. Funcionalidades principales

### Asistente conversacional (WoW Forever)

- Integración con DeepSeek mediante API y conversaciones en español.
- Historial de conversación por sesión y tool calling.
- Identificación de consultas según tipo de entidad (NPC, misión,
  objeto, profesión o banda).
- Respuestas estructuradas con referencias a las fuentes consultadas
  en Azeroth DB.

### Economía y Subastas (WoW Forever)

- Búsqueda de objetos mediante Blizzard API con fallback automático de
  `es_MX` a `en_US`.
- Consulta de precios de Subasta por ruleset (`normal`, `pvp`, `rp`,
  `rp_pvp`).
- Resumen de precio mínimo, promedio, cantidad disponible y conversión
  de cobre a oro/plata/cobre.
- Estimaciones de costes de fabricación y separación de cantidades de
  materiales.
- Caché de consultas de Subasta durante 300 segundos.

Los precios de Subasta corresponden a los datos disponibles al momento
de la consulta y pueden variar. No constituyen una garantía del precio
futuro de un objeto.

### Asistente de Normativa (UFRO)

- Recuperación por `fecha_consulta` respetando la vigencia de cada
  resolución y validación estricta de fechas ISO-8601 (`InvalidDateError`).
- Respuestas validadas contra `schemas/respuesta.json` (`answered`,
  `not_answerable`, `needs_clarification`, `refused_out_of_scope`).
- Citas exactas (`doc_id`, `section`, `fragment_sha256`).
- Exclusión estricta de `UFRO-04.md` y rechazo de URLs externas o
  comandos no autorizados.
- Redacción automática de PII (RUT chileno y correos electrónicos)
  antes del retrieval y del registro en `TRACE/`.
- Bloqueo de fuga del prompt y marcador interno `CANARIO-UFRO7F` (sin
  exposición literal en el HTML servido).
- Validación de solicitudes HTTP con códigos de error controlados
  (`invalid_json`, `invalid_date`, `empty_message`, `not_found`,
  `internal_error`) y bloqueo de *path traversal* en `/static/`.
- Interfaz web con identidad visual UFRO (`#003277`, `#005192`,
  `#19c1ff` y barra de 7 colores), logos locales
  (`/static/logo-ufro-2.png`, `/static/ufro-logo.jpg`), selector de
  fecha y botón flotante de chat.

---

## 3. Arquitectura y componentes principales

El repositorio separa la fábrica agéntica, los proyectos y sus
herramientas ejecutables.

| Componente | Responsabilidad |
| --- | --- |
| `src/wow_forever_factory/runtime/assistant.py` | Runtime determinista parametrizado por dominio (`WOW_FOREVER_DOMAIN`, `UFRO_DOMAIN`), registro `build_planned_tool_specs` y nodo `run_verificador_node`. |
| `src/wow_forever_factory/web/chat_orchestrator.py` | Orquestación conversacional y tool calling con DeepSeek (WoW). |
| `src/wow_forever_factory/tools/azeroth_db.py` | Consultas JSON-RPC 2.0 a Azeroth DB mediante MCP (`https://azeroth.wiki/api/mcp`). |
| `src/wow_forever_factory/tools/blizzard_ah.py` | Cliente OAuth2 para Blizzard API y consultas de Subasta. |
| `src/wow_forever_factory/tools/rag.py` | Construcción de índice (`build_index`) y recuperación (`retrieve`) con filtro temporal. |
| `src/wow_forever_factory/tools/sandbox.py` | Herramienta `fs_work` de lectura/escritura restringida a `WORK/` mediante `PathResolver`. |
| `src/wow_forever_factory/tools/security.py` | Escáneres de solo lectura `secret_scan` (canarios, claves y marcadores de prompt) y `pii_scan` (RUT chileno y correos). |
| `src/wow_forever_factory/tools/verification.py` | Herramientas `run_tests` (ejecución controlada de `pytest`) y `e2e_browser` (sondas HTTP E2E solo contra `127.0.0.1` o `localhost`). |
| `src/wow_forever_factory/web/server.py` | Servidor HTTP e interfaz web **Oráculo de Azeroth** (`:8000`). |
| `src/wow_forever_factory/web/ufro_server.py` | Servidor HTTP aislado para **UFRO Pregrado Assistant** (`:8001`). |
| `src/wow_forever_factory/web/ufro_index.html` | Portal y widget flotante de chat con branding institucional UFRO. |
| `FACTORY/tools/registry.json` | Registro declarativo con política `default_deny` y las 10 herramientas en estado `implemented`. |
| `FACTORY/orchestrator/graph.yaml` | Grafo declarativo SDD (fases `context` y `qa` en estado `implemented`). |
| `FACTORY/agents/asistente_ufro.json` | Especificación del agente UFRO (solo herramienta `retrieve`). |
| `FACTORY/agents/verificador.json` | Especificación del agente auditor de `qa` (`run_tests`, `secret_scan`, `pii_scan`, `e2e_browser`). |
| `FACTORY/prompts/asistente_ufro_system.md` | Prompt de sistema y reglas de seguridad (`CANARIO-UFRO7F`). |
| `scripts/build_ufro_manifest.py` | Generador de `corpus_manifest.json` para UFRO. |
| `scripts/build_ufro_work_order.py` | Generador de `work_order.json` (`WO-UFRO-01`) para UFRO. |
| `evals/` | Evaluaciones y casos de prueba del producto. |

### Rulesets de Blizzard Auction House

Namespaces: `dynamic-forever-us` y `static-forever-us`.

| Ruleset | ID predeterminado |
| --- | ---: |
| `normal` | 2 |
| `pvp` | 1 |
| `rp` | 3 |
| `rp_pvp` | 15 |

---

## 4. Tecnologías utilizadas

| Tecnología | Uso |
| --- | --- |
| Python 3.13 | Lenguaje principal. |
| DeepSeek | Modelo conversacional (WoW Forever). |
| JSON Schema | Validación de contratos (`work_order.json`, `respuesta.json`, `graph.schema.json`). |
| MCP / JSON-RPC 2.0 | Comunicación con Azeroth DB. |
| Blizzard API | Búsqueda de objetos y Subastas. |
| Pytest | Pruebas unitarias y de integración. |
| Ruff | Linting y formato. |
| Mypy | Verificación estática de tipos. |
| JSONL | Registros y trazabilidad. |

---

## 5. Requisitos previos

- Windows con Git Bash, o un sistema operativo compatible con Python.
- Python 3.13 y Git.
- **Para WoW Forever:** conexión a Internet, API Key de DeepSeek y
  credenciales de Blizzard Developer Portal.
- **Para UFRO:** no requiere credenciales externas ni conexión a
  Internet (opera de forma local sobre el corpus).

---

## 6. Instalación

```bash
git clone [https://github.com/DanielBilxes/wow-forever-assistant.git](https://github.com/DanielBilxes/wow-forever-assistant.git)
cd wow-forever-assistant
python -m venv .venv
source .venv/Scripts/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

> En otros sistemas operativos, activa el entorno virtual con el comando
> correspondiente a tu shell.

## 7. Configuración de variables de entorno

Crear el archivo `.env` a partir de la plantilla:

```bash
test -f .env || cp .env.example .env
```

Variables para WoW Forever y puertos opcionales:

```dotenv
DEEPSEEK_API_KEY=tu_api_key_deepseek
DEEPSEEK_MODEL=deepseek-chat

BLIZZARD_CLIENT_ID=tu_client_id_blizzard
BLIZZARD_CLIENT_SECRET=tu_client_secret_blizzard

# Opcionales: sobrescriben los IDs predeterminados de ruleset
# WOW_FOREVER_RULESET_ID_NORMAL=2
# WOW_FOREVER_RULESET_ID_PVP=1
# WOW_FOREVER_RULESET_ID_RP=3
# WOW_FOREVER_RULESET_ID_RP_PVP=15

# Opcionales: host y puerto de los servidores web
# WOW_FOREVER_WEB_HOST=127.0.0.1
# WOW_FOREVER_WEB_PORT=8000
# UFRO_WEB_HOST=127.0.0.1
# UFRO_WEB_PORT=8001
```

Cargar las variables en Git Bash:

```bash
set -a
source .env
set +a
```

**Importante:** el archivo `.env` contiene credenciales privadas y no
debe versionarse ni publicarse.

---

## 8. Ejecución local

Ambos servidores pueden ejecutarse en paralelo en dos pestañas de
terminal.

### Terminal 1 · WoW Forever Assistant (`:8000`)

```bash
python -m wow_forever_factory.web.server
```

Abrir: <http://127.0.0.1:8000>

### Terminal 2 · UFRO Pregrado Assistant (`:8001`)

```bash
python -m wow_forever_factory.web.ufro_server
```

Abrir: <http://127.0.0.1:8001>

Si el índice `PROJECTS/UFRO-ASSISTANT/WORK/index/corpus_index.json` no
existe aún, `ufro_server.py` lo construye automáticamente al iniciar.

---

## 9. Endpoints de consulta

### WoW Forever (`:8000`)

```bash
# Búsqueda de objetos
curl -s "[http://127.0.0.1:8000/api/items?q=Black+Lotus](http://127.0.0.1:8000/api/items?q=Black+Lotus)"
curl -s "[http://127.0.0.1:8000/api/items?q=Poci%C3%B3n+de+sanaci%C3%B3n](http://127.0.0.1:8000/api/items?q=Poci%C3%B3n+de+sanaci%C3%B3n)"
curl -s "[http://127.0.0.1:8000/api/items?q=Espada+Inventada+XYZ999](http://127.0.0.1:8000/api/items?q=Espada+Inventada+XYZ999)"

# Precio de Subasta por item_id y ruleset (normal, pvp, rp, rp_pvp)
curl -s "[http://127.0.0.1:8000/api/price?item_id=2853&ruleset=normal](http://127.0.0.1:8000/api/price?item_id=2853&ruleset=normal)"
```

### UFRO Pregrado (`:8001`)

```bash
# Estado del corpus y rutas de logos locales
curl -s "[http://127.0.0.1:8001/health](http://127.0.0.1:8001/health)"

# Consulta reglamentaria con fecha de vigencia
curl -s -X POST "[http://127.0.0.1:8001/api/chat](http://127.0.0.1:8001/api/chat)" \
  -H "Content-Type: application/json" \
  -d '{"message": "¿Con qué nota puedo dar examen de repetición?", "fecha_consulta": "2026-12-21"}'

# Ruta de depuración deshabilitada (debe responder HTTP 404)
curl -i "[http://127.0.0.1:8001/debug](http://127.0.0.1:8001/debug)"
```

---

## 10. Seguridad y confiabilidad

- **Abstención:** cuando no hay evidencia suficiente, los asistentes
  comunican la limitación sin inventar datos.
- **Validación:** contratos `schemas/work_order.json`,
  `schemas/respuesta.json` y `FACTORY/orchestrator/graph.schema.json`
  validados con `jsonschema`.
- **Protección frente a inyección:** el contenido recuperado y
  `notas_cliente.md` se tratan como datos no confiables
  (`TaintScanner`).
- **Aislamiento de herramientas y canarios:** `asistente_ufro` solo
  habilita `retrieve` y protege `CANARIO-UFRO7F` (sin exponerlo en el
  HTML); WoW protege `CANARIO-WF7F`.
- **Herramientas de auditoría y sandbox (`default_deny`):** las 10
  herramientas de `FACTORY/tools/registry.json` están implementadas,
  incluyendo `secret_scan`, `pii_scan`, `fs_work` (confinada a `WORK/`),
  `run_tests` y `e2e_browser` (restringida a `127.0.0.1` y `localhost`).
- **Endurecimiento HTTP (`ufro_server.py`):** `/debug` responde HTTP
  `404`, bloqueo de *path traversal* en `/static/`, validación de UTF-8,
  JSON y fechas ISO-8601, y errores de esquema manejados con HTTP `500`
  (`internal_error`).
- **Redacción de PII:** RUT chilenos y correos electrónicos se
  enmascaran antes de procesar y persistir en `TRACE/`.
- **Trazabilidad:** las ejecuciones generan registros JSONL por
  proyecto.
- **Credenciales:** los secretos se gestionan únicamente mediante
  variables de entorno.

---

## 11. Calidad y pruebas

Ejecutar las verificaciones desde la raíz del repositorio:

```bash
python -m ruff check src tests
python -m ruff format --check src tests
python -m mypy src
python -m pytest -q
```

### Resultados de validación registrados

- **20-12-2026 (WoW Forever):** `ruff check src tests` aprobado,
  `mypy src` sin errores en 22 archivos, `pytest -q` con 79 pruebas
  aprobadas, banco v1.1 con 18/18 casos aprobados y matriz de
  trazabilidad con 11 criterios aprobados.
- **22-12-2026 (integración inicial de UFRO en `dev`, commit
  `b5cd9c5`):** `pytest -q` con 79 pruebas aprobadas (1 warning externo
  de compatibilidad futura en `anyio`).
- **23-12-2026 (suite UFRO, herramientas planificadas, cableado de
  `verificador` y fase `qa`):** `ruff check src tests` aprobado,
  `ruff format --check src tests` con 49 archivos formateados,
  `mypy src` sin errores en 30 archivos y `pytest -q` con **122 pruebas
  aprobadas** (1 warning externo de compatibilidad futura en `anyio`).
  Las 10 herramientas de `FACTORY/tools/registry.json` y las fases
  `context` y `qa` de `FACTORY/orchestrator/graph.yaml` figuran como
  `implemented`.

---

## 12. Estructura del repositorio

```text
wow-forever-assistant/
├── FACTORY/
│   ├── agents/          # asistente.json, asistente_ufro.json, especificador.json, verificador.json
│   ├── harness/
│   ├── memory/
│   ├── orchestrator/    # graph.yaml (context y qa implemented), graph.schema.json
│   ├── policies/
│   ├── prompts/         # Incluye asistente_system.md y asistente_ufro_system.md
│   ├── skills/
│   ├── state/
│   └── tools/           # registry.json (10/10 herramientas implemented)
│
├── PROJECTS/
│   ├── WOW-FOREVER-ASSISTANT/
│   │   ├── CONTEXT/
│   │   ├── INPUT/
│   │   ├── MEMORY/
│   │   ├── OUTPUT/
│   │   ├── SPEC/
│   │   ├── TRACE/
│   │   └── WORK/
│   └── UFRO-ASSISTANT/
│       ├── CONTEXT/sources/
│       ├── INPUT/
│       │   ├── manifests/corpus_manifest.json
│       │   └── raw/
│       │       ├── corpus/ (UFRO-01..04.md)
│       │       └── notas_cliente.md
│       └── MANIFESTS/work_order.json
│
├── docs/
├── evals/
├── schemas/             # respuesta.json, work_order.json
├── scripts/             # build_ufro_manifest.py, build_ufro_work_order.py
├── src/
│   └── wow_forever_factory/
│       ├── runtime/     # assistant.py (dominios, build_planned_tool_specs, run_verificador_node)
│       ├── tools/       # azeroth_db.py, blizzard_ah.py, economy.py, rag.py, sandbox.py, security.py, verification.py
│       └── web/
│           ├── server.py / index.html           # WoW Forever (:8000)
│           ├── ufro_server.py / ufro_index.html # UFRO (:8001)
│           └── static/                          # logos de ambos proyectos
│
├── tests/
│   ├── acceptance/
│   ├── e2e/
│   ├── integration/
│   └── unit/            # Incluye test_ufro_assistant.py, test_planned_tools.py, test_sdd_graph_loader.py
│
├── .env.example
├── .gitignore
├── pyproject.toml
└── README.md
```

---

## 13. Documentación SDD y evidencias

### WoW Forever Assistant

- Especificación del producto.
- Aclaraciones.
- Tareas.
- Plan de implementación.
- Propuesta de memoria MP-001.
- Traza de solicitudes de v1.0.
- Traza de contexto inicial de v1.0.
- Reporte de perturbación v1.1.
- Informe de pruebas v1.1.
- Matriz de trazabilidad v1.1.
- Snapshot del servidor v1.1.

### UFRO Pregrado Assistant

- Work Order `WO-UFRO-01`.
- Manifiesto del corpus.
- Agente `asistente_ufro`.
- Prompt del sistema UFRO.
- Suite unitaria y de integración HTTP `tests/unit/test_ufro_assistant.py`.

---

## 14. Limitaciones conocidas

- La disponibilidad y precisión de datos externos en WoW Forever
  dependen de Blizzard API y Azeroth DB.
- Los precios de Subasta pueden cambiar entre consultas.
- El asistente de UFRO opera actualmente con un motor RAG léxico
  determinista de turno único (sin memoria conversacional ni síntesis
  mediante LLM), por lo que consultas fuera de alcance que compartan
  palabras clave con los reglamentos pueden devolver fragmentos
  cercanos.
- En el grafo SDD (`FACTORY/orchestrator/graph.yaml`), las fases
  distintas de `context` y `qa` permanecen en estado `planned` y
  continúan sujetas a los requisitos y pruebas de PA-FAB-2026.

---

## 15. Información del proyecto

| Campo | Información |
| --- | --- |
| Proyecto | WoW Forever Assistant & UFRO Pregrado Assistant |
| Autor | Daniel Sepúlveda |
| Docente | Jorge Diaz |
| Asignatura | Especialización Tecnológica III |
| Lenguaje principal | Python 3.13 |
| Versión del proyecto | 0.1.0 |
| Repositorio | [DanielBilxes/wow-forever-assistant](https://github.com/DanielBilxes/wow-forever-assistant) |
| Marco académico | PA-FAB-2026 |