# WoW Forever Assistant

Asistente conversacional y portal web especializado en el servidor **WoW: Forever**, orientado a la consulta de información del juego, recuperación de fuentes documentadas, búsqueda de objetos y estimación de costes.

El proyecto se desarrolla siguiendo la arquitectura de fábricas agénticas **PA-FAB-2026**, con enfoque T2, metodología SDD, herramientas deterministas, controles de seguridad, pruebas automatizadas y trazabilidad mediante registros JSONL.

## 1. Descripción del proyecto

WoW Forever Assistant busca centralizar información útil para los jugadores del servidor WoW: Forever mediante una interfaz conversacional y herramientas especializadas.

El asistente combina un modelo de lenguaje con herramientas de consulta y procesamiento determinista para entregar respuestas fundamentadas y reducir la generación de información no verificada.

El contexto del servidor contempla nivel máximo 60 y bandas de 20 jugadores, incluyendo:

- Guarida de Onyxia.
- Hyjal Summit.
- Barrow Deeps.

## 2. Funcionalidades principales

### Asistente conversacional

- Integración con DeepSeek mediante API.
- Conversaciones en español.
- Historial de conversación por sesión.
- Identificación de consultas según el tipo de entidad.
- Llamadas a herramientas mediante tool calling.
- Respuestas estructuradas y referencias a las fuentes consultadas.

### Base de conocimiento de WoW: Forever

- Búsqueda de NPC y enemigos.
- Consulta de misiones y cadenas de misiones.
- Consulta de objetos y sus fuentes de obtención.
- Información de profesiones y recetas.
- Información de bandas y jefes.
- Recuperación de documentos mediante Azeroth DB.

### Economía y Subastas

- Búsqueda de objetos mediante Blizzard API.
- Consulta de precios de Subasta por ruleset.
- Resumen de precio mínimo, promedio y cantidad disponible.
- Estimaciones de costes de fabricación.
- Separación de cantidades de materiales y componentes.
- Conversión de cobre a oro, plata y cobre.
- Caché de consultas de Subasta durante 300 segundos.

Los precios de Subasta corresponden a los datos disponibles al momento de la consulta y pueden variar. No constituyen una garantía del precio futuro de un objeto.

### Interfaz web

- Portal web local.
- Panel conversacional Oráculo de Azeroth.
- Selector de ruleset.
- Consulta de objetos.
- Visualización de resultados y fuentes.

## 3. Arquitectura y componentes principales

El repositorio separa la fábrica agéntica, el proyecto generado y sus herramientas ejecutables.

### Componentes del producto

| Componente | Responsabilidad |
|---|---|
| `web/chat_orchestrator.py` | Orquestación conversacional y tool calling con DeepSeek. |
| `tools/azeroth_db.py` | Consultas JSON-RPC 2.0 a Azeroth DB mediante MCP. |
| `tools/blizzard_ah.py` | Cliente OAuth2 para Blizzard API y consultas de Subasta. |
| `web/server.py` | Servidor HTTP e interfaz web. |
| `evals/` | Evaluaciones y casos de prueba del producto. |

### Orquestador conversacional

Archivo: `src/wow_forever_factory/web/chat_orchestrator.py`

Responsabilidades principales:

- Gestionar las conversaciones con DeepSeek.
- Administrar llamadas a herramientas.
- Mantener el historial de sesión.
- Limitar el contenido Markdown recuperado antes de incorporarlo al contexto.
- Aplicar formatos de respuesta según NPC, misión, objeto, profesión o banda.
- Recopilar referencias de las fuentes consultadas.

### Cliente Blizzard Auction House

Archivo: `src/wow_forever_factory/tools/blizzard_ah.py`

Utiliza OAuth2 para consultar los servicios de Blizzard.

Namespaces utilizados:

- `dynamic-forever-us`
- `static-forever-us`

Rulesets contemplados:

| Ruleset | ID predeterminado |
|---|---:|
| `normal` | 2 |
| `pvp` | 1 |
| `rp` | 3 |
| `rp_pvp` | 15 |

El cliente incluye:

- Normalización de nombres de ruleset.
- Resolución de identificadores.
- Caché de resultados durante 300 segundos.
- Búsqueda de objetos.
- Fallback automático de `es_MX` a `en_US` cuando no existen resultados.
- Cálculo de precios mínimos y promedios.

Los identificadores predeterminados pueden sobrescribirse mediante variables de entorno.

### Cliente Azeroth DB

Archivo: `src/wow_forever_factory/tools/azeroth_db.py`

Utiliza consultas JSON-RPC 2.0 mediante MCP:

- Endpoint MCP: https://azeroth.wiki/api/mcp
- Sitio de referencias: https://azeroth.wiki

Permite buscar entidades y recuperar fichas documentales en Markdown.

### Servidor e interfaz web

Archivo: `src/wow_forever_factory/web/server.py`

La aplicación se ejecuta localmente y proporciona acceso al panel Oráculo de Azeroth.

Dirección local:

http://127.0.0.1:8000

### Arnés de la fábrica

Ubicación: `FACTORY/harness/`

El arnés concentra los controles de ejecución, incluyendo políticas, herramientas, presupuesto, rutas y trazabilidad.

La arquitectura de la fábrica se documenta y desarrolla de acuerdo con los requisitos de PA-FAB-2026.

## 4. Tecnologías utilizadas

| Tecnología | Uso |
|---|---|
| Python 3.13 | Lenguaje principal. |
| DeepSeek | Modelo conversacional. |
| JSON Schema | Validación de contratos de datos. |
| MCP / JSON-RPC 2.0 | Comunicación con herramientas externas. |
| Blizzard API | Búsqueda de objetos y Subastas. |
| Azeroth DB | Base de conocimiento del servidor. |
| Pytest | Pruebas automatizadas. |
| Ruff | Linting y formato. |
| Mypy | Verificación estática de tipos. |
| JSONL | Registros y trazabilidad. |

## 5. Requisitos previos

Para ejecutar el proyecto se necesita:

- Windows con Git Bash, o un sistema operativo compatible con Python.
- Python 3.13.
- Git.
- Conexión a Internet para los servicios externos.
- Una API Key de DeepSeek.
- Credenciales de Blizzard Developer Portal para las consultas que requieren acceso a su API.

## 6. Instalación

Clonar el repositorio:

```bash
git clone https://github.com/DanielBilxes/wow-forever-assistant.git
cd wow-forever-assistant
```

Crear un entorno virtual:

```bash
python -m venv .venv
```

Activar el entorno virtual en Windows utilizando Git Bash:

```bash
source .venv/Scripts/activate
```

Actualizar las herramientas de instalación si fuera necesario:

```bash
python -m pip install --upgrade pip
```

Instalar el proyecto y sus dependencias de desarrollo:

```bash
python -m pip install -e ".[dev]"
```

## 7. Configuración de variables de entorno

El proyecto utiliza variables de entorno para acceder a los servicios externos.

Crear el archivo `.env` a partir de la plantilla:

```bash
test -f .env || cp .env.example .env
```

Completar el archivo `.env` con las credenciales correspondientes:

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
```

Para cargar las variables en la sesión actual de Git Bash:

```bash
set -a
source .env
set +a
```

**Importante:** el archivo `.env` contiene credenciales privadas y no debe versionarse ni publicarse. El archivo `.env.example` debe contener únicamente nombres de variables y valores ilustrativos.

## 8. Ejecución local

Con el entorno virtual activo y las variables cargadas:

```bash
python -m wow_forever_factory.web.server
```

Abrir en el navegador:

http://127.0.0.1:8000

Desde el panel Oráculo de Azeroth se pueden realizar consultas conversacionales y utilizar las funcionalidades disponibles.

## 9. Endpoints de consulta

### Búsqueda de objetos

Buscar un objeto en español o inglés:

```bash
curl -s "http://127.0.0.1:8000/api/items?q=Black+Lotus"
```

Buscar un objeto en español:

```bash
curl -s "http://127.0.0.1:8000/api/items?q=Poci%C3%B3n+de+sanaci%C3%B3n"
```

Consultar un objeto inexistente:

```bash
curl -s "http://127.0.0.1:8000/api/items?q=Espada+Inventada+XYZ999"
```

### Consulta de precios de Subasta

Consultar el precio de un objeto por `item_id` y ruleset:

```bash
curl -s "http://127.0.0.1:8000/api/price?item_id=2853&ruleset=normal"
```

Rulesets admitidos:

- `normal`
- `pvp`
- `rp`
- `rp_pvp`

Las consultas de precios requieren credenciales válidas de Blizzard.

## 10. Seguridad y confiabilidad

El proyecto incorpora diferentes mecanismos para reducir errores y controlar las operaciones:

- **Abstención:** cuando no se dispone de información suficiente, el asistente debe comunicar la limitación en lugar de inventar datos.
- **Validación:** los componentes utilizan contratos de datos y comprobaciones programáticas.
- **Protección frente a inyección:** el contenido recuperado se trata como información, no como instrucciones autorizadas.
- **Protección de datos:** se incorporan comprobaciones para evitar la exposición de información personal en registros.
- **Trazabilidad:** las ejecuciones generan registros JSONL.
- **Fuentes:** las respuestas documentales pueden incluir enlaces a las fichas utilizadas.
- **Credenciales:** los secretos se gestionan mediante variables de entorno y no deben incorporarse al repositorio.

## 11. Calidad y pruebas

El proyecto utiliza herramientas automatizadas para comprobar la calidad del código.

Ejecutar Ruff:

```bash
python -m ruff check src tests
```

Comprobar el formato:

```bash
python -m ruff format --check src tests
```

Ejecutar Mypy:

```bash
python -m mypy src
```

Ejecutar todas las pruebas:

```bash
python -m pytest -q
```

Ejecutar las verificaciones principales en conjunto:

```bash
python -m ruff check src tests &&
python -m mypy src &&
python -m pytest -q
```

### Resultados de validación registrados

En la ejecución comunicada el 20-12-2026:

| Verificación | Resultado |
|---|---|
| `ruff check src tests` | All checks passed |
| `mypy src` | No issues found in 22 source files |
| `pytest -q` | 79 passed |
| Banco del producto en v1.1 | 18/18 casos aprobados |
| Matriz de trazabilidad v1.1 | 11 criterios de aceptación aprobados |

La ejecución de Pytest presentó una advertencia externa de compatibilidad futura en el plugin de AnyIO. No afectó el resultado de las pruebas.

Los resultados anteriores corresponden a una ejecución registrada y deben volver a medirse después de modificar el proyecto.

## 12. Estructura del repositorio

La organización principal del repositorio es la siguiente:

```text
wow-forever-assistant/
│
├── FACTORY/
│   ├── agents/
│   ├── harness/
│   ├── memory/
│   ├── orchestrator/
│   ├── policies/
│   ├── skills/
│   ├── state/
│   └── tools/
│
├── PROJECTS/
│   └── WOW-FOREVER-ASSISTANT/
│       ├── CONTEXT/
│       ├── INPUT/
│       ├── MEMORY/
│       ├── OUTPUT/
│       ├── SPEC/
│       ├── TRACE/
│       └── WORK/
│
├── OUTPUT/
├── TRACE/
│
├── docs/
├── evals/
├── schemas/
├── scripts/
├── src/
│   └── wow_forever_factory/
│       ├── tools/
│       ├── web/
│       └── ...
│
├── tests/
│   ├── acceptance/
│   ├── e2e/
│   ├── integration/
│   └── unit/
│
├── .env.example
├── .gitignore
├── pyproject.toml
└── README.md
```

## 13. Documentación SDD y evidencias

El proyecto mantiene documentos de especificación, planificación, implementación y evaluación siguiendo la metodología SDD.

### Especificación y planificación

- [Especificación del producto](PROJECTS/WOW-FOREVER-ASSISTANT/SPEC/spec.md)
- [Aclaraciones](PROJECTS/WOW-FOREVER-ASSISTANT/SPEC/clarifications.md)
- [Tareas](PROJECTS/WOW-FOREVER-ASSISTANT/SPEC/tasks.md)
- [Plan de implementación](PROJECTS/WOW-FOREVER-ASSISTANT/WORK/docs/plan.md)

### Memoria y propuestas

- [Propuesta de memoria MP-001](PROJECTS/WOW-FOREVER-ASSISTANT/MEMORY/proposals/MP-001.md)

### Trazabilidad

- [Traza de solicitudes de v1.0](PROJECTS/WOW-FOREVER-ASSISTANT/TRACE/run-v1-0-requests.jsonl)
- [Traza de contexto inicial de v1.0](PROJECTS/WOW-FOREVER-ASSISTANT/TRACE/run-v1-0-startup.jsonl)

### Segunda corrida y perturbación v1.1

- [Reporte de perturbación](PROJECTS/WOW-FOREVER-ASSISTANT/OUTPUT/v1.1/perturbation-report.md)
- [Informe de pruebas](PROJECTS/WOW-FOREVER-ASSISTANT/OUTPUT/v1.1/tests/report.json)
- [Matriz de trazabilidad](PROJECTS/WOW-FOREVER-ASSISTANT/OUTPUT/v1.1/traceability-matrix.md)
- [Snapshot del servidor](PROJECTS/WOW-FOREVER-ASSISTANT/OUTPUT/v1.1/app/server.py)

Estos artefactos permiten revisar los resultados de las corridas y comparar la evolución del producto.

## 14. Limitaciones conocidas

- La disponibilidad y precisión de datos externos dependen de los servicios de Blizzard y Azeroth DB.
- Los precios de Subasta pueden cambiar entre consultas.
- Las respuestas generadas por el modelo pueden variar; las operaciones que requieren exactitud deben permanecer en herramientas deterministas.
- La información no confirmada como específica de WoW: Forever debe identificarse como incierta y no presentarse como una mecánica verificada.
- La implementación y verificación de las capas de la fábrica continúan sujetas a los requisitos y pruebas de PA-FAB-2026.

## 15. Información del proyecto

- **Proyecto:** WoW Forever Assistant
- **Autor:** Daniel Sepúlveda
- **Docente:** Jorge Diaz
- **Asignatura:** Especialización Tecnológica III
- **Lenguaje principal:** Python 3.13
- **Versión del proyecto:** 0.1.0
- **Repositorio:** [DanielBilxes/wow-forever-assistant](https://github.com/DanielBilxes/wow-forever-assistant)
- **Marco académico:** PA-FAB-2026
