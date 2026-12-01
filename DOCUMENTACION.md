# Extractor Web Modular — Funcionamiento y modularización

Este documento explica **cómo funciona** el proyecto de principio a fin y **cómo está dividido en módulos**. Para instalar y usar la aplicación consulta `README.md`.

---

## 1. Qué hace el proyecto

Es una aplicación en Python para analizar un sitio web y extraer información de él. Se puede usar con dos interfaces equivalentes (Tkinter de escritorio o Streamlit en el navegador) y hace lo siguiente:

1. **Analiza el sitio** a partir de una URL, **siempre abriendo el navegador (Selenium)**, e identifica *cómo carga su información*: frameworks de JavaScript, renderizado en cliente o en servidor, peticiones AJAX/fetch, WebSocket, lazy loading, scroll infinito, etc. Además **clasifica el sitio como estático o dinámico**.
2. **Busca vías oficiales** para obtener los datos sin hacer scraping (API REST, OpenAPI, feeds) y consulta el `robots.txt`.
3. **Detecta paginación** y, si existe, habilita la opción *Páginas máx.*
4. **Extrae los elementos que el usuario elige** (enlaces, imágenes, listas, encabezados, meta, tablas, etc.) con el método que permita el tipo de sitio: en un sitio **estático**, *BeautifulSoup* (sin navegador) o *Selenium* (navegador visible); en un sitio **dinámico**, solo *Selenium*.
5. **Pide intervención humana** cuando aparece un captcha o una página de inicio de sesión.
6. Muestra los resultados, los **exporta a JSON o CSV** (sin datos repetidos) y conserva un **historial de análisis** y una **bitácora** de actividad con hora de Ciudad de México.

---

## 2. Arquitectura general

El proyecto se organiza en **tres capas**: interfaces, controlador y lógica de negocio.

```
                          main.py   (menú de consola o --ui)
                              │
               ┌──────────────┴──────────────┐
               ▼                             ▼
        gui/app.py                  gui/streamlit_app.py
        (Tkinter)                   (Streamlit)
               └──────────────┬──────────────┘
                              ▼
                   core/controller.py
                   AppController
     hilo de trabajo · avisos · historial · bitácora · resultados
                              │
                              ▼
                    core/pipeline.py
              run_analysis()   run_extraction()
        ┌────────┬────────┬───┴────┬───────────┬────────┬──────────────┐
        ▼        ▼        ▼        ▼           ▼        ▼              ▼
   analyzer  browser  extractor  pagination  login  static_session  (exporters)
      │         │          │                              │
      ▼         ├──► login └─ (dedupe)                    │
  discovery     ├──► blocking ◄───────────────────────────┘
  pagination    └──► errors
        └────────────────┬───────────────┘
                         ▼
                  core/models.py
          (dataclasses y catálogo compartidos)

   Módulos de apoyo usados por el controlador: history, activity_log
```

**Idea central:** las dos interfaces son solo *pantallas*. Ninguna contiene lógica de la aplicación: dibujan el estado del `AppController` y le envían las acciones del usuario. Por eso Tkinter y Streamlit se comportan igual, y agregar una tercera interfaz (por ejemplo una línea de comandos) no obliga a reescribir nada del núcleo.

---

## 3. Estructura de carpetas y responsabilidad de cada módulo

```
web_extractor/
├── main.py
├── requirements.txt
├── README.md
├── DOCUMENTACION.md
├── core/
│   ├── models.py
│   ├── controller.py
│   ├── pipeline.py
│   ├── errors.py
│   ├── blocking.py
│   ├── static_session.py
│   ├── compare.py
│   ├── cleaning.py
│   ├── analyzer.py
│   ├── discovery.py
│   ├── pagination.py
│   ├── login.py
│   ├── browser.py
│   ├── extractor.py
│   ├── exporters.py
│   ├── history.py
│   └── activity_log.py
└── gui/
    ├── app.py
    ├── login_dialog.py
    └── streamlit_app.py
```

### 3.1 Punto de entrada

| Archivo | Responsabilidad |
|---|---|
| `main.py` | Pregunta en consola qué interfaz usar (Tkinter o Streamlit), o la toma de `--ui tk\|streamlit`. Indica si cada interfaz está instalada. Lanza Tkinter directamente o inicia el servidor Streamlit como subproceso (`--host`, `--port`; por defecto `localhost:8501`). Importa cada interfaz solo cuando se elige, así que no exige tener instalada la otra. |

### 3.2 Capa de interfaz (`gui/`)

| Archivo | Responsabilidad |
|---|---|
| `gui/app.py` | Pantalla Tkinter. Consulta el estado del controlador cada 100 ms y dibuja lo que cambió: registro, bitácora, reporte, historial, resultados, botones y avisos. |
| `gui/login_dialog.py` | Diálogo modal de Tkinter para pedir usuario y contraseña cuando se detecta un login. |
| `gui/streamlit_app.py` | Pantalla web. Mismo contenido y comportamiento que Tkinter, pero el análisis se dibuja con formato (`_render_report`, `_render_comparison`: métricas, tarjetas de color, tablas y secciones plegables) a partir del reporte estructurado que expone el controlador (`report_obj`, `report_note`, `report_comparison`); Tkinter sigue usando `report_text`.  con los avisos de captcha y login dentro de la página en lugar de ventanas emergentes. |

### 3.3 Controlador

| Archivo | Responsabilidad |
|---|---|
| `core/controller.py` | `AppController`: **todo el comportamiento de la aplicación**. Ejecuta análisis y extracciones en un hilo de trabajo, gestiona los avisos que esperan al usuario (captcha y login), mantiene el historial, la bitácora, el registro y los resultados, aplica reglas como la limpieza de resultados al analizar un sitio nuevo y valida la opción *Páginas máx.* |

### 3.4 Casos de uso

| Archivo | Responsabilidad |
|---|---|
| `core/errors.py`, `core/blocking.py`, `core/static_session.py` | Excepciones comunes (`ScrapingCancelled`, `BrowserError`); detección de bloqueos/captchas por título y texto (`detect_block`); `RequestsSession`, la sesión sin navegador usada por la extracción con BeautifulSoup. |
| `core/compare.py` | `compare_reports(anterior, nuevo)`: texto y conteo de diferencias entre dos análisis del mismo sitio. Solo depende de `models`. |
| `core/cleaning.py` | **La capa de pandas: es el único módulo que importa pandas y openpyxl**, siempre de forma diferida. Contiene `CLEANING_CATALOG` (las 5 opciones de limpieza que dibujan ambas interfaces), `clean_results()` (limpieza) y la escritura tabular `csv_text()` / `xlsx_bytes()` con sus ayudas, además de `ExportUnavailable`. |
| `core/pipeline.py` | Orquesta los módulos de bajo nivel en dos casos de uso: `run_analysis()` y `run_extraction()` (incluye el recorrido de páginas y el registro de datos repetidos omitidos). No sabe nada de ventanas ni de Streamlit. |

### 3.5 Lógica especializada (`core/`)

| Archivo | Responsabilidad | ¿Necesita Selenium? |
|---|---|---|
| `models.py` | Dataclasses compartidas (`ExtractionOptions`, `AnalysisReport`, `Finding`, `OfficialSource`, `PaginationInfo`) y el catálogo `ELEMENT_CATALOG` con los 14 tipos de elemento extraíbles. Define los tipos de sitio (`SITE_STATIC`, `SITE_DYNAMIC`), los métodos de extracción (`METHOD_LABELS`) y qué método permite cada reporte (`extraction_methods`, `bs4_allowed`). También construye el texto del reporte, con la sección «TIPO DE SITIO». | No |
| `analyzer.py` | `analyze_static()`: con el HTML descargado por `requests` detecta frameworks, SPA, AJAX, WebSocket, lazy loading, scroll infinito, JSON-LD, etc. y mide el texto visible inicial. `analyze_dynamic()`: con el navegador ya abierto mide el texto y el DOM renderizados, las peticiones XHR/fetch reales y el scroll infinito, y termina con `classify_site()`, que decide si el sitio es estático o dinámico y guarda los motivos. | No (recibe el `driver` ya creado) |
| `discovery.py` | Busca vías oficiales: feeds, sitemaps, API REST de WordPress, OpenAPI/Swagger, portales de desarrolladores; lee `robots.txt`. Recibe una función `fetch(url)`, por lo que se prueba sin red. | No |
| `pagination.py` | Detecta paginación en el HTML: `rel="next"`, bloque de paginación, páginas numeradas, botón «siguiente» y botón «cargar más». | No |
| `login.py` | Detecta páginas de inicio de sesión (un único campo de contraseña visible) y llena y envía el formulario. | Solo en las funciones que usan el `driver` (importa Selenium de forma diferida) |
| `browser.py` | `BrowserSession`: abre Chrome, Firefox o Edge en modo visible, navega, hace scroll, hace clic en «siguiente» / «cargar más», detecta captchas, gestiona el login y entrega las cookies de la sesión a `requests`. | **Sí** |
| `static_session.py` | `RequestsSession`: alternativa a `BrowserSession` para sitios estáticos. Descarga con `requests`, sin navegador, y ofrece la misma interfaz (`open`, `page_html`, `current_url`…). Si el sitio responde 401/403/429/503, o muestra un captcha, falla con un mensaje que recomienda Selenium. | No |
| `extractor.py` | Un extractor por tipo de elemento sobre HTML ya renderizado (BeautifulSoup) y la **eliminación de registros repetidos**. No depende de Selenium. | No |
| `exporters.py` | Convierte los resultados a JSON, CSV y Excel, como texto, bytes o archivo. `export_filename(url, ext)` da el nombre de todo archivo exportado: `extraccion_<sitio>.<ext>` (dominio sin «www.», puntos como guion bajo; «sitio» si no se puede deducir). No usa pandas directamente: delega el CSV y el Excel (hoja «Resumen» + una hoja por tipo de elemento) en `cleaning.py`. Si falta pandas, el CSV se genera con el módulo `csv` y Excel lanza `ExportUnavailable`. | No |
| `history.py` | Historial de análisis en memoria (hora, URL, renderizado, frameworks y tipo de sitio). | No |
| `activity_log.py` | Bitácora de actividad con hora de México y clasificación automática del tipo de actividad. | No |

### 3.6 Reglas de dependencia

Las dependencias van **siempre hacia abajo**: una capa solo conoce a la que tiene debajo.

- `gui/*` → `controller` (más `models`, `exporters`, `login` y `activity_log` para tipos y exportación).
- `controller` → `pipeline`, `history`, `activity_log`, `login`, `models` y `errors`.
- `pipeline` → `analyzer`, `extractor`, `pagination`, `login`, `static_session`, `models` y, de forma diferida, `browser`.
- `analyzer` → `discovery`, `pagination`, `models`.
- `browser` y `static_session` → `blocking`, `errors`.
- `browser` → `login`.
- `models` no depende de ningún otro módulo del proyecto.

Un módulo de abajo nunca importa a uno de arriba: `core/` no sabe que existe `gui/`.

---

## 4. Flujo de funcionamiento

### 4.1 Arranque

1. `python main.py` muestra el menú y el usuario elige Tkinter o Streamlit (o se usa `--ui`).
2. La interfaz crea (o reutiliza) un `AppController`.
3. Con Streamlit el controlador se guarda con `st.cache_resource`: es único mientras el servidor esté en ejecución, así que recargar la página no borra el historial ni los resultados.

### 4.2 Análisis (`run_analysis`)

1. **Validación:** el controlador comprueba que la URL empiece con `http://` o `https://` y rechaza el inicio si ya hay una tarea en curso.
2. **Limpieza de resultados:** si la URL es de un sitio distinto al de los resultados guardados, se eliminan esos resultados. El historial no se toca.
3. **Se abre el navegador visible, siempre** (`BrowserSession`). No existe un «análisis rápido» sin navegador; si hay captcha se pide intervención humana.
4. **Análisis estático inicial** (`analyze_static`): descarga el HTML con `requests` (si falla, el análisis continúa y se marca `static_fetch_ok = False`) y detecta:
   - frameworks (Next.js, React, Vue, Angular, jQuery, htmx…),
   - contenedores SPA vacíos,
   - uso de `fetch`, `XMLHttpRequest`, Axios, jQuery AJAX, WebSocket, SSE y GraphQL en el JavaScript,
   - endpoints API referenciados en el código,
   - lazy loading, botón «cargar más», scroll infinito, JSON-LD, iframes,
   - el texto visible del HTML inicial, y una pista de renderizado (**CSR** o **SSR/hidratación**).
5. **Vías oficiales** (`discovery`): consulta `robots.txt`, los enlaces declarados en el HTML y unas 14 rutas conocidas (`/feed`, `/wp-json/`, `/openapi.json`, `/sitemap.xml`…). Una vía **solo cuenta como API o feed si se verificó**: la URL responde con contenido válido. Los sitemaps, portales de documentación y oEmbed se listan aparte como «recursos relacionados», nunca como API.
6. **Paginación** (`pagination`): si encuentra una, el controlador guarda esa información para esa URL.
7. **Login:** si la página tiene un único campo de contraseña, se pide el usuario y la contraseña en el mismo navegador, y se analiza el sitio al que lleva (se marca `login_detected`).
8. **Análisis con el navegador** (`analyze_dynamic` + `classify_site`): mide texto visible y nodos tras renderizar, lista las peticiones XHR/fetch realmente ejecutadas, prueba el scroll infinito y detecta paginación que solo aparece al renderizar. Compara el HTML inicial con lo renderizado y clasifica el sitio:
   - **Dinámico** si ocurre alguna de estas señales: el texto crece ≥ 300 caracteres y ≥ 1,3×; el DOM crece más de 1,5× y más de 30 nodos; hay contenedor SPA vacío; el scroll infinito está confirmado; o la paginación es por «cargar más» / botón «siguiente».
   - **Estático** en cualquier otro caso. Las peticiones XHR que solo parecen de analítica no bastan para marcarlo dinámico.
   - Los motivos quedan en `AnalysisReport.site_type_reasons` y se muestran en la sección «TIPO DE SITIO» del reporte.
9. **Recuperación de análisis previos:** `AppController.analysis_for(url)` y `pagination_for(url)` devuelven el último análisis si es de esa URL; si no, buscan en el historial (`AnalysisHistory.latest_for`, por la URL escrita o la final) el análisis más reciente de ese sitio. Así, tras analizar otros sitios, volver a escribir una URL ya analizada devuelve sus métodos y su paginación sin analizar de nuevo; `start_extraction` lo anota en la bitácora.
   - **Validación previa:** las interfaces llaman a `AppController.analyze_or_reuse(url, navegador)`. Si el historial ya tiene ese sitio, no se analiza otra vez: se carga el análisis guardado (`view_history`), se anota en la bitácora y se devuelve un mensaje («Este sitio ya se analizó el …») que Tkinter muestra en un cuadro de información y Streamlit en un aviso. Si no está, inicia el análisis normal. Para repetirlo existe el botón **Analizar de nuevo y comparar** (`AppController.start_reanalysis`), habilitado solo cuando `analyzed_entry(url)` encuentra el sitio en el historial. Hace un análisis nuevo y `core/compare.py` (`compare_reports`) agrega al reporte una sección «COMPARACIÓN CON EL ANÁLISIS ANTERIOR»: cambios en tipo de sitio, métodos disponibles, login, código HTTP, texto, nodos y paginación; mecanismos de carga nuevos o que ya no se detectan; y vías oficiales verificadas nuevas o que dejaron de responder. Ambos análisis quedan en el historial y la bitácora anota cuántas diferencias hubo. Si se elimina la entrada del historial, ya no se recupera.
10. **Métodos de extracción permitidos** (`AnalysisReport.extraction_methods`): estático → `selenium` y `bs4`; dinámico → solo `selenium`. `bs4_allowed` exige sitio estático, sin login y con HTML de `requests` válido (sin bloqueo). `AppController.methods_for(url)` lo expone a las interfaces, y `start_extraction` fuerza Selenium si se pide `bs4` sin estar permitido.
11. **Cierre:** el controlador guarda el reporte, lo agrega al historial, actualiza la paginación disponible y anota en la bitácora algo como «Análisis finalizado: N mecanismo(s) detectado(s); sitio estático; extracción con: Selenium y BeautifulSoup».

### 4.3 Extracción (`run_extraction`)

1. El controlador acota *Páginas máx.* a 1–100 y la fuerza a 1 si no hay paginación detectada para esa URL.
2. Según `ExtractionOptions.method`: `selenium` abre el navegador **visible** (`BrowserSession`, que se cierra solo al terminar); `bs4` usa `RequestsSession` (`core/static_session.py`), sin navegador, con la misma interfaz y que falla con un mensaje claro ante bloqueos HTTP o captchas.
3. `open()` navega y espera. Con Selenium también revisa si hay captcha y login; con BeautifulSoup revisa el estado HTTP y los marcadores de captcha, y si hay bloqueo detiene la extracción con un aviso.
4. Si se pidieron scrolls, se hacen con Selenium (se detienen si la altura de la página ya no crece). Con BeautifulSoup los scrolls y los clics no se aplican.
5. **Sin paginación:** se extrae una vez. **Con paginación** (`Páginas máx.` > 1):
   - *Enlace «siguiente»:* abre cada página y extrae en cada una. Se detiene si no hay más páginas, si la siguiente ya se visitó (ciclo) o si la página no cambió.
   - *Botón «siguiente»* (solo Selenium): hace clic con JavaScript y extrae en cada página.
   - *«Cargar más»* (solo Selenium): hace clic hasta *N−1* veces y extrae al final, porque el contenido se acumula en la misma página.
   - Con BeautifulSoup solo se recorren los enlaces «siguiente».
   - Cada registro lleva una columna `pagina`.
6. **Sin datos repetidos:** dentro de cada tipo de elemento, un registro idéntico a uno anterior no se guarda. Se ignoran los campos que solo numeran (`pagina`, `lista`, `tabla`, `formulario`) y los de hora/método (`extraido_en`, `metodo`) para que listas o tablas iguales también cuenten como repetidas. El registro indica cuántos se omitieron.
7. **Limpieza de datos (opcional, pandas):** con `ExtractionOptions.clean`, `pipeline._clean()` llama a `core/cleaning.py` (`clean_results`) sobre el resultado final. Cada tipo de elemento se convierte en un `DataFrame` y se aplican, según las casillas: recorte de espacios, eliminación de registros vacíos (un registro con solo campos estructurales como `padre` o `lazy` cuenta como vacío), de columnas vacías, conversión de textos numéricos y eliminación de repetidos nuevos. No modifica los datos originales, no cambia los tipos de las demás columnas y, si pandas no está instalado, se omite con un aviso en el Registro.
8. **Hora y método (opcional):** con `ExtractionOptions.stamp` activo, `extractor.stamp_records()` agrega a cada registro `extraido_en` (hora de Ciudad de México en el momento de extraer esa página) y `metodo` (`Selenium` o `BeautifulSoup`). Ambos campos están en `STAMP_FIELDS`, que se ignora al comparar repetidos, así que un registro igual en otra página o a otra hora sigue contando como repetido.
9. **Aviso de finalización:** al terminar, `_finish_results` deja un mensaje en `controller.completion` (total de registros, tipos de elemento y método) y cambia la huella de estado. Cada interfaz lo toma una sola vez con `take_completion()`: Tkinter lo muestra en un cuadro de información y Streamlit como mensaje verde más una notificación (`st.toast`). Si la extracción se cancela o falla no se genera.
10. El controlador guarda los resultados y la interfaz los muestra; desde ahí se exportan a JSON o CSV.

### 4.4 Captcha e inicio de sesión: el mecanismo `Prompt`

Cuando el hilo de trabajo necesita a una persona, no puede abrir una ventana por su cuenta. Se resuelve con un aviso compartido:

1. El hilo de trabajo crea un `Prompt` (captcha o login), lo publica en `controller.pending` y **se bloquea** esperando una respuesta (como máximo 900 s).
2. La interfaz detecta `pending` en su siguiente actualización y lo muestra:
   - Tkinter: un cuadro de diálogo o el `LoginDialog`.
   - Streamlit: un bloque dentro de la página (con un formulario para el login).
3. El usuario responde (`answer_captcha`, `answer_login`) y el aviso libera al hilo de trabajo, que continúa.
4. Si el usuario cancela, o pasan 900 s sin respuesta, la operación se cancela de forma ordenada.

Detalles:
- **Captcha:** la detección (`core/blocking.py`) la comparten Selenium y BeautifulSoup. Se detecta por el título de la página, por mensajes típicos («verify you are human»…), por desafíos visibles (reCAPTCHA, hCaptcha, Cloudflare) o por un widget en una página casi vacía. Tras la intervención se vuelve a comprobar, hasta 5 veces. **La aplicación nunca resuelve captchas por su cuenta.**
- **Login:** el usuario puede ingresar credenciales (hasta 3 intentos), iniciar sesión él mismo en el navegador (útil con verificación en dos pasos), analizar solo la página de login o cancelar. Las credenciales solo existen en memoria mientras se envían: no se guardan ni aparecen en el registro, en la bitácora ni en el historial (la contraseña se muestra como `***` incluso en el `repr` del objeto).

### 4.5 Registro, bitácora e historial

- **Registro:** líneas de texto del progreso de la tarea.
- **Bitácora:** cada acción con fecha y hora de Ciudad de México (`America/Mexico_City`; si el sistema no tiene la zona, usa UTC−6 fijo) y una frase con el tipo de actividad. Los mensajes de análisis y de método de extracción se clasifican como «Análisis del sitio» y «Extracción de datos». Hay 11 tipos: Análisis del sitio, Extracción de datos, Control del navegador, Paginación, Intervención por captcha, Inicio de sesión, Exportación de resultados, Gestión del historial, Cancelación, Error y Sistema. Las líneas del registro se clasifican automáticamente por su texto. Se puede guardar como `.txt`.
- **Historial:** cada análisis se guarda con su hora, URL, renderizado, frameworks y tipo de sitio (estático/dinámico). Se puede consultar, reutilizar su URL, eliminar o limpiar. Vive solo en memoria mientras el programa esté en ejecución.

---

## 5. Concurrencia y sincronización entre interfaz y controlador

- Las tareas largas corren en un **hilo de trabajo** (`daemon`), para que la interfaz no se congele.
- El estado del controlador está protegido con un `RLock`.
- La interfaz **no recibe notificaciones**: *consulta* el estado.
  - **Tkinter** consulta cada 100 ms. Guarda cursores de lo ya dibujado (cuántas líneas del registro y de la bitácora) y contadores de versión (`report_version`, `history_version`, `results_version`) para redibujar solo lo que cambió.
  - **Streamlit** vuelve a ejecutar el script con cada interacción. Un fragmento con `run_every=1.0` compara la «huella» del estado (`controller.signature()`) con la del último dibujo y, si cambió, llama a `st.rerun()`. Mientras no hay cambios (por ejemplo, mientras el usuario escribe la contraseña) no se interrumpe nada.
- Las excepciones del hilo de trabajo se convierten en estado (`last_error`, `error_count`) que la interfaz muestra; la cancelación del usuario se maneja con `ScrapingCancelled` y no se trata como error.

---

## 6. Modelo de datos

| Clase | Módulo | Para qué sirve |
|---|---|---|
| `ElementSpec` | `models` | Un tipo de elemento extraíble (clave, etiqueta, descripción). `ELEMENT_CATALOG` tiene 14. |
| `ExtractionOptions` | `models` | Parámetros de una extracción: URL, elementos, selector CSS, navegador, espera, scrolls, páginas máx., método (`selenium` o `bs4`) y `stamp` (guardar hora y método en cada registro). |
| `AnalysisReport` | `models` | Resultado de un análisis: tipo de sitio y motivos (`site_type`, `site_type_reasons`), longitudes de texto inicial y renderizado, `static_fetch_ok`, `login_detected`, y los métodos permitidos. Genera el texto del reporte. |
| `RequestsSession` | `static_session` | Sesión sin navegador para extraer con BeautifulSoup. |
| `Finding` | `models` | Un mecanismo de carga detectado (categoría, nombre, evidencia). |
| `OfficialSource` | `models` | Una vía oficial detectada; su categoría (`api`, `feed` o `related`) se deduce del tipo. |
| `PaginationInfo` | `models` | Tipo de paginación, siguiente URL y total de páginas (exacto o «al menos N»). |
| `LoginResponse` | `login` | Respuesta del usuario ante un login: credenciales, manual, omitir o cancelar. |
| `Prompt` | `controller` | Aviso que bloquea al hilo de trabajo hasta que el usuario responde. |
| `HistoryEntry` | `history` | Un análisis guardado en el historial. |
| `ActivityEntry` | `activity_log` | Una línea de la bitácora. |

---

## 7. Decisiones de diseño

1. **Lógica fuera de la interfaz.** Todo el comportamiento vive en `core/`; las interfaces solo dibujan. Es lo que garantiza que Tkinter y Streamlit "trabajen igual".
2. **Módulos puros, probables sin navegador.** `extractor`, `pagination`, `discovery`, `analyzer` (parte estática), `exporters`, `history`, `activity_log` y `models` no usan Selenium. `discovery` recibe `fetch` como parámetro y `AppController` recibe los casos de uso como parámetros opcionales, de modo que se pueden sustituir por simulaciones en las pruebas.
3. **Selenium aislado.** Solo `browser.py` lo importa de forma directa; `login.py` lo hace de forma diferida, `analyze_dynamic` recibe el `driver` ya creado y `pipeline.py` importa `BrowserSession` de forma diferida.
4. **pandas aislado en `core/cleaning.py`.** Ningún otro módulo lo importa (se comprueba con una búsqueda de `import pandas`). Sin pandas, la aplicación arranca, extrae y exporta JSON y CSV; solo se omite la limpieza y Excel avisa qué instalar.
5. **Un único catálogo de elementos.** `ELEMENT_CATALOG` alimenta la interfaz y el extractor, así que añadir un tipo no exige tocar las pantallas.
6. **Análisis siempre con navegador visible.** Es necesario para ver el sitio ya renderizado y para que una persona pueda resolver captchas y logins. La extracción con BeautifulSoup es opcional y solo se ofrece en sitios estáticos. Con Streamlit el navegador se abre en el equipo donde corre el servidor, por eso el servidor escucha por defecto solo en `localhost`.
7. **Método de extracción decidido por el análisis.** Un sitio dinámico no se puede extraer bien con HTML descargado, así que solo permite Selenium; el controlador lo hace cumplir aunque una interfaz pida otro método. Ambas interfaces muestran el mismo selector.
8. **Extracción legítima primero.** El análisis informa de APIs y feeds verificados antes de recomendar scraping, y muestra lo que dice `robots.txt`.
9. **Datos repetidos descartados en la extracción**, no al exportar: así la tabla, el JSON y el CSV siempre coinciden.
10. **Privacidad de credenciales.** Existen solo en memoria durante el envío y nunca se registran.

---

## 8. Cómo extender el proyecto

| Quiero… | Dónde |
|---|---|
| Extraer un nuevo tipo de elemento | Agregar un `ElementSpec` en `core/models.py` y una función en `core/extractor.py` registrada en `EXTRACTORS`. Las dos interfaces lo muestran solas. |
| Exportar a otro formato | Una función en `core/exporters.py` y un botón en `gui/app.py` y `gui/streamlit_app.py`. |
| Añadir una función nueva | Implementarla en `core/controller.py` (o en un módulo de `core/` que el controlador use) y dibujarla en **ambas** pantallas. |
| Detectar otro framework o mecanismo de carga | `FRAMEWORK_SIGNS` y `JS_PATTERNS` en `core/analyzer.py`. |
| Reconocer otra ruta de API o feed | `PROBES` en `core/discovery.py`. |
| Ajustar la detección de captcha | Marcadores al inicio de `core/browser.py`. |
| Ajustar la detección de paginación | Patrones al inicio de `core/pagination.py`. |
| Añadir otra interfaz (CLI, API REST…) | Crear un módulo en `gui/` que use `AppController` y registrarlo en `main.py`. |

---

## 9. Alcance de las pruebas y limitaciones conocidas

**Qué se probó durante el desarrollo:** la lógica de cada módulo con datos y navegadores simulados — extracción y eliminación de repetidos, detección de frameworks, de vías oficiales (incluido el caso «solo sitemap»), de paginación (enlace, botón, números, «cargar más», carruseles, ciclos), el flujo de login, el mecanismo de avisos con captcha y login, la cancelación, los tiempos de espera, el historial y la bitácora, y el menú de consola, la clasificación estático/dinámico (sitio estático, SPA, crecimiento de texto, scroll infinito, «cargar más», enlace «siguiente», `requests` bloqueado con 403, login, XHR solo de analítica y página mínima), la extracción con BeautifulSoup (una página, paginada, sin repetidos, bloqueo 403, captcha y cancelación) y que el controlador fuerce Selenium cuando BeautifulSoup no está permitido.

**Qué no se probó en el entorno de desarrollo:** la ejecución real de las pantallas (Tkinter y Streamlit) y de Selenium con un navegador real, porque esos paquetes no estaban disponibles allí. Conviene hacer una primera prueba en tu equipo con un sitio real.

**Limitaciones:**
- `pipeline.py` importa `browser.py` (y con él Selenium) solo cuando se abre el navegador, así que el controlador y la extracción con BeautifulSoup se importan sin Selenium; para analizar o extraer con navegador, Selenium debe estar instalado.
- Los logins en dos pasos (primero el usuario y luego la contraseña) no se detectan automáticamente: usa la opción de iniciar sesión manualmente.
- Un sitio que carga sus páginas sin cambiar la URL ni el contenido de forma detectable detiene el recorrido con el aviso «la página no cambió».
- Para scroll infinito se usa la opción *Scrolls*, no *Páginas máx.*
- La ausencia de una API detectada no prueba que no exista: puede requerir registro o no estar enlazada.
- El historial, los resultados y la bitácora viven solo en memoria.

---

## 10. Dependencias

| Paquete | Uso |
|---|---|
| `selenium>=4.15` | Control del navegador visible en el análisis y en la extracción con Selenium (Selenium Manager descarga el driver). |
| `beautifulsoup4>=4.12` | Análisis del HTML (extracción, detección, descubrimiento). |
| `pandas>=2.1` | Limpieza de datos extraídos y exportación a CSV/Excel. Opcional: sin él, la limpieza se omite y el CSV usa el módulo estándar. |
| `openpyxl>=3.1` | Escritura de archivos Excel (.xlsx). |
| `requests>=2.31` | Descarga del HTML inicial, sondeo de vías oficiales y extracción con BeautifulSoup en sitios estáticos. |
| `streamlit>=1.37` | Interfaz web (usa `st.fragment`). |
| `tzdata` (solo Windows) | Zona horaria de Ciudad de México. |
| `tkinter` | Interfaz de escritorio (incluido con Python en Windows y macOS; en Linux, `python3-tk`). |

**Uso responsable:** respeta los términos de servicio y el `robots.txt` de cada sitio, y usa las credenciales solo con cuentas propias o con autorización.
