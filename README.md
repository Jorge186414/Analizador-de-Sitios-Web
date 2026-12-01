# Extractor Web Modular

Aplicación de escritorio (Tkinter) para analizar un sitio web, identificar cómo carga su información y extraer los elementos que elijas usando Selenium con el navegador **visible**.

## Instalación y uso

```bash
pip install -r requirements.txt
python main.py                  # menú en consola: eliges Tkinter o Streamlit
python main.py --ui tk          # directo a la ventana de escritorio
python main.py --ui streamlit   # directo al servidor web (http://localhost:8501)
```

Opciones de Streamlit: `--port 8600` y `--host localhost` (por defecto solo escucha en tu equipo; no lo expongas a la red porque la app controla un navegador y pide credenciales).

### Dos interfaces, el mismo funcionamiento

Tkinter y Streamlit son solo "pantallas": ambas dibujan el estado de `core/controller.py` y le envían las acciones del usuario. Por eso tienen las mismas funciones: análisis, extracción, avisos de captcha y de login, historial, registro, bitácora (hora de Ciudad de México), cancelar y exportar.

Diferencias propias del medio:
- **Streamlit** muestra los avisos de captcha/login en la página (no en ventanas emergentes), la bitácora va con lo más reciente primero y la exportación es una descarga del navegador.
- Streamlit conserva historial, resultados y bitácora mientras el servidor siga en ejecución, aunque recargues la página.
- El navegador de Selenium siempre se abre **en el equipo donde corre el programa**. Con Streamlit, ejecútalo en tu propio equipo para poder ver el navegador y resolver captchas.

Requiere Python 3.10+, Tkinter (incluido en Python de Windows/macOS; en Linux: `sudo apt install python3-tk`) y Chrome, Firefox o Edge instalado. Selenium Manager (incluido en Selenium 4.6+) descarga el driver automáticamente.

## Flujo

1. **Ingresa la URL** y presiona *Analizar sitio*.
   - El análisis **siempre abre el navegador (Selenium)**; no hay opción de «análisis profundo». Primero se descarga el HTML con requests y después se compara con lo que muestra el navegador tras renderizar: frameworks JS, contenedores SPA vacíos, fetch/XHR/Axios/jQuery AJAX, WebSocket, SSE, GraphQL, lazy loading, paginación, botón "cargar más", scroll infinito, JSON-LD, iframes, endpoints referenciados.
   - **Vías oficiales** (solo cuenta como API o feed lo que se **verificó**: la URL responde con datos válidos; sitemaps, portales de documentación y oEmbed se listan aparte como «recursos relacionados», no como API): antes de hacer scraping, el análisis indica si el sitio ofrece una API o un feed para obtener datos de forma legítima (feeds RSS/Atom/JSON, sitemaps, API REST de WordPress, OpenAPI/Swagger, portales de desarrolladores) y qué dice su `robots.txt` sobre la URL. Solo hace peticiones GET normales a rutas conocidas del mismo sitio.
   - **Paginación**: detecta enlace «siguiente» (`rel="next"`, bloques de paginación, páginas numeradas), botón «siguiente» sin enlace y botón «cargar más». Si la hay, se habilita **Páginas máx.** en las opciones de navegador (en ambas interfaces) para elegir cuántas páginas recorrer al extraer (1 = solo la actual, tope 100). Los resultados llevan una columna `pagina` y se omiten los registros idénticos que se repiten entre páginas (por ejemplo, el menú). El recorrido se detiene si no hay más páginas, si la siguiente ya se visitó (ciclo) o si la página no cambia; los captchas se atienden en cada página. Para scroll infinito usa la opción *Scrolls*.
   - **Tipo de sitio (estático o dinámico):** se marca *dinámico* si el texto o el DOM crecen de forma notable al renderizar, si hay contenedor SPA vacío, scroll infinito o paginación «cargar más»/«siguiente» por botón; en otro caso, *estático*. El reporte muestra los motivos.
   - **Método de extracción según el tipo:** sitio **estático** → *BeautifulSoup* (requests, sin navegador) o *Selenium*; sitio **dinámico** → solo *Selenium*. BeautifulSoup también se desactiva si el sitio pide login o respondió con bloqueo (401/403/429/503) o captcha. Sin análisis previo solo está disponible Selenium. La selección aparece en ambas interfaces.
2. **Marca los elementos** a extraer (a, img, ul, ol, li, h1-h6, meta, p, table, button, form, iframe, script, JSON-LD) y/o un selector CSS propio.
3. **Extraer datos** (sin datos repetidos: si un registro idéntico aparece más de una vez, solo se conserva la primera aparición, tanto en la tabla como en el JSON y el CSV; el Registro indica cuántos se omitieron): se abre el navegador visible. Si se detecta un captcha o bloqueo, la app muestra un aviso para que lo resuelvas en la ventana del navegador y presiones *Aceptar* para continuar (o *Cancelar* para abortar).
   - Opción **Guardar hora de extracción (CDMX) y método usado**: agrega a cada registro las columnas `extraido_en` (hora de Ciudad de México, `AAAA-MM-DD HH:MM:SS`; con paginación, la de cada página) y `metodo` (`Selenium` o `BeautifulSoup`). No afectan la detección de repetidos.
   - **Análisis recuperado:** si escribes una URL que ya analizaste antes (aunque después hayas analizado otros sitios), la app recupera su análisis más reciente del historial: tipo de sitio, métodos de extracción permitidos y paginación. Así puedes extraer sin volver a analizar; la bitácora indica cuándo se usó un análisis guardado.
   - **Validación previa en el historial:** al presionar *Analizar sitio*, primero se revisa el historial. Si el sitio ya se analizó, no se repite el análisis: se muestra el mensaje «Este sitio ya se analizó el …», se carga el análisis guardado y puedes extraer de inmediato. Si quieres analizarlo otra vez, se habilita el botón **Analizar de nuevo y comparar**: hace un análisis nuevo y agrega al reporte una comparación con el anterior (tipo de sitio, métodos disponibles, texto y DOM, paginación, mecanismos nuevos o que desaparecieron y vías oficiales). Ambos análisis quedan en el historial.
   - En **Streamlit** el análisis se muestra con formato: métricas de resumen, tarjetas de color (tipo de sitio, vías oficiales, paginación, recomendación), tablas de mecanismos y de la comparación, secciones plegables para los detalles y, al final, el reporte en texto. Tkinter sigue mostrando el reporte en texto.
   - **Limpieza de datos (pandas, opcional):** casillas para *recortar espacios y normalizar saltos de línea*, *quitar registros vacíos*, *quitar columnas vacías*, *convertir textos numéricos a números* (los códigos con ceros a la izquierda, como «007», no se tocan) y *quitar repetidos que aparezcan tras la limpieza*. Se aplica al resultado final y el Registro indica cuánto cambió. Todas vienen apagadas.
   - Al terminar la extracción aparece un **aviso de finalización** (cuadro de información en Tkinter; mensaje verde y notificación en Streamlit) con el total de registros y el método usado. No aparece si la extracción se cancela o falla.
4. **Exporta** (los archivos se llaman `extraccion_<sitio>.<ext>`, por ejemplo `extraccion_ejemplo_com.csv`; el sitio es el dominio sin «www.» y con los puntos como guion bajo) a JSON, CSV o **Excel** (.xlsx: una hoja «Resumen» y una hoja por tipo de elemento, con encabezados en negrita y primera fila fija). Al analizar un sitio distinto se eliminan los resultados de la extracción anterior (si re-analizas el mismo sitio se conservan); el historial de análisis siempre se conserva.

**Páginas con inicio de sesión:** si la URL es un login (un único campo de contraseña visible), la app abre el navegador y te pide las credenciales en un diálogo. Se escriben en el formulario del navegador y, una vez dentro, se analiza o extrae el sitio al que lleva. También puedes iniciar sesión tú mismo en el navegador (útil con verificación en dos pasos) o analizar solo la página de login. Las credenciales solo existen en memoria durante el envío: no se guardan ni aparecen en el registro ni en la bitácora. Como el análisis siempre usa el navegador, también se detectan logins hechos con JavaScript (SPA).

Además:
- **Historial**: pestaña junto al análisis con todos los análisis hechos mientras el programa está abierto (solo en memoria).
- **Bitácora de actividad**: sección inferior que registra cada acción con fecha y hora de Ciudad de México y una frase con el tipo de actividad (análisis, extracción, control del navegador, intervención por captcha, exportación, historial, cancelación, error). Se puede guardar como `.txt`.

## Estructura

```
web_extractor/
├── main.py                # punto de entrada: elige Tkinter o Streamlit
├── requirements.txt
├── core/                  # lógica (sin interfaz), compartida por ambas pantallas
│   ├── controller.py      # AppController: hilo de trabajo, avisos, historial, bitácora
│   ├── models.py          # catálogo de elementos, opciones, reporte
│   ├── analyzer.py        # detección de mecanismos de carga (estático + dinámico)
│   ├── browser.py         # sesión Selenium visible + detección de captcha + login
│   ├── pagination.py      # detección de paginación (siguiente / números / cargar más)
│   ├── discovery.py       # busca API / feeds / sitemaps oficiales y lee robots.txt
│   ├── login.py           # detección y llenado de formularios de inicio de sesión
│   ├── extractor.py       # extractores por tipo (BeautifulSoup, sin Selenium)
│   ├── exporters.py       # JSON / CSV
│   ├── history.py         # historial de análisis en memoria
│   ├── activity_log.py    # bitácora con hora de Ciudad de México
│   └── pipeline.py        # casos de uso: run_analysis, run_extraction
└── gui/
    ├── app.py             # pantalla Tkinter
    ├── login_dialog.py    # diálogo de credenciales (Tkinter)
    └── streamlit_app.py   # pantalla web Streamlit
```

## Extender

- **Nuevo tipo de elemento**: agrega un `ElementSpec` en `core/models.py` y una función en `core/extractor.py` registrada en `EXTRACTORS`. La GUI lo muestra sola.
- **Nuevo formato de exportación**: añade una función en `core/exporters.py` y un botón en cada pantalla (`gui/app.py` y `gui/streamlit_app.py`).
- **Nueva función de la app**: impleméntala en `core/controller.py` y dibújala en ambas pantallas, para que sigan trabajando igual.
- **Otra detección de captcha**: ajusta los marcadores al inicio de `core/browser.py`.

## Uso responsable

Respeta los términos de servicio y el `robots.txt` de cada sitio, y no uses la herramienta para eludir controles de acceso. La app **no resuelve captchas automáticamente**: siempre pide intervención humana.
