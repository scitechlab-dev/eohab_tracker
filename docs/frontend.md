# Interfaz del dashboard

Todo el front vive en tres archivos y **no tiene build step**: se sirven tal
cual y el navegador los ejecuta.

| Archivo | Responsabilidad |
|---|---|
| `site_monitor/templates/base.html` | Envoltura HTML: `<head>`, metadatos, favicon, Leaflet (CSS/JS) y bloques de Jinja. |
| `site_monitor/templates/dashboard.html` | La vista única completa: barra superior, panel lateral (3 pestañas), drawer de simulaciones y modal de información. |
| `site_monitor/static/js/dashboard.js` | Toda la lógica: mapa, capas, filtros, trayectorias, fiabilidad, alta de sitios. |
| `site_monitor/static/css/dashboard.css` | Tema oscuro, glassmorphism, adaptación a tablet/celular y overrides de Leaflet. |
| `site_monitor/static/favicon.svg` | Marca del proyecto (ver §1). |

**Cache-busting**: las plantillas no enlazan los estáticos a pelo, usan
`{{ static_v('css/dashboard.css') }}`. Ese helper (context processor
`inject_static_version` en `app.py`) le añade `?v=<mtime>`, así que en cuanto un
archivo cambia en disco, el navegador y Cloudflare piden la versión nueva. No
hace falta purgar caché al desplegar.

---

## 1. Identidad visual

**Favicon** (`static/favicon.svg`): la marca es **el perfil de vuelo que la
plataforma calcula** —ascenso, altitud de burst y descenso sobre la línea de
horizonte—, no un globo. Está construida para leerse a 16 px: cuatro formas,
trazo grueso de 5,5 unidades, un único punto de énfasis (el burst) y degradado
`#6fe3c4 → #4fa3ff` sobre el fondo `#0e1117` de la app. Se declara también como
`apple-touch-icon`, y `<meta name="theme-color">` fija el color de la barra del
navegador en móvil.

**Paleta** (variables CSS en `:root`, `dashboard.css`):

| Variable | Valor | Uso |
|---|---|---|
| `--bg` | `#0e1117` | Fondo de la app |
| `--panel` / `--panel-solid` | `rgba(24,29,41,.82)` / `#181d29` | Superficies de vidrio y opacas |
| `--text` / `--muted` | `#eef1f7` / `#9aa3ba` | Texto principal y secundario |
| `--accent` / `--accent-2` | `#4fa3ff` / `#6fe3c4` | Acento primario y secundario |
| `--ok` / `--warn` / `--danger` | `#57d38c` / `#f5b942` / `#ff6b6b` | Estado (contacto NOAA, avisos, errores) |

**Criterio de iconografía: sin emoji.** Los emoji se renderizan distinto en cada
sistema operativo, no heredan el color del tema y dan aspecto de prototipo. La
interfaz usa **SVG en línea, monocromo y con `currentColor`** (el ojo de la
columna "mostrar", el chevron del drawer, las flechas de viento), o
simplemente texto. El estado no se comunica con círculos ni bolitas de color,
sino con **el borde izquierdo y el rótulo del chip**.

---

## 2. Anatomía de la vista

```
┌───────────────────────────────────────────────────────────────┐
│ barra superior: marca · chips NOAA/Clima/Monitoreo · botón "i" │
├───────────────┬───────────────────────────────────────────────┤
│ panel lateral │                                    control de │
│  · Nuevo punto│              MAPA                     capas → │
│  · Filtros    │          (pantalla completa)                  │
│  · Fiabilidad │                                               │
│               ├───────────────────────────────────────────────┤
│               │ drawer: tabla de simulaciones + trayectorias   │
└───────────────┴───────────────────────────────────────────────┘
```

- **Chips de estado**: `NOAA` (vigencia del dataset; verde si Tawhiri responde
  con datos frescos, **rojo si no responde o si el dataset tiene más de 12 h** —
  NOAA publica 4 ciclos/día, así que algo más viejo indica que el pipeline
  updater→Tawhiri está parado), `CLIMA` (mín–máx y probabilidad de lluvia de hoy)
  y `MONITOREO` (nº de sitios y de simulaciones). Se alimentan de `/api/status`
  y `/api/weather`.
- **Panel lateral**: colapsable con el tirador lateral (en celular es un botón
  flotante). Tres pestañas: alta de sitios, filtros y fiabilidad.
- **Drawer inferior**: tabla del historial, plegable desde su cabecera.
- **Modal "i"**: qué es el proyecto, cómo se usa, créditos y contacto. Se abre
  por delegación de eventos y se cierra con Esc o clic fuera.

---

## 3. Capas del mapa

Dos grupos en el control de capas (arriba a la derecha), con rótulo propio:

**Tipo de mapa** (excluyentes): Oscuro (por defecto), Claro, Satélite, Relieve,
Calles. La elección se recuerda en `localStorage` (`hab-base`).

**Capas de datos** (combinables) — definidas en la constante `OVERLAYS` de
`dashboard.js`, que fija etiqueta, capa y visibilidad inicial:

| Capa | Visible al abrir | Origen |
|---|---|---|
| Sitios monitoreados | sí | `/api/sites` |
| Radio AAC (5 nm) | sí | `/api/sites` (círculo de radio fijo) |
| Trayectorias | sí | `/api/simulations/<id>/trajectory` |
| Aterrizajes (mapa de calor) | no | `/api/heatmap` |
| Precipitación NOAA | sí | `/api/weather/grid` |
| Temperatura NOAA | no | `/api/weather/grid` |
| Viento NOAA | no | `/api/weather/grid` |

La capa **Radio AAC** dibuja alrededor de cada punto de lanzamiento un círculo
de `AAC_RADIUS_NM` (5) millas náuticas —el radio máximo de operación que exige
la regulación— en trazo discontinuo ámbar, para ver de un vistazo si las
trayectorias/aterrizajes quedan dentro o fuera.

### Mostrar todo / Ocultar todo

Debajo de la lista hay dos botones que activan o limpian **las siete capas de
una vez** (`setAllOverlays`). El botón que no haría nada se deshabilita solo:
con todo visible se apaga "Mostrar todo", con todo oculto se apaga "Ocultar
todo". El estado se sincroniza escuchando los eventos `overlayadd` /
`overlayremove` del mapa, así que también se actualiza cuando el usuario marca
casillas a mano.

> **Detalle de implementación.** Leaflet reconstruye la lista de capas cada vez
> que cambia el estado, pero `_update()` solo vacía las dos listas internas. Por
> eso el rótulo "Capas de datos" y la botonera se insertan en el **formulario
> contenedor**, no dentro de las listas: sobreviven a los redibujados.

### Representación de las capas de clima

- **Precipitación**: celda coloreada por probabilidad de lluvia (azul → violeta
  → ámbar → rojo). Por debajo del 10 % no se pinta, para no tapar el mapa.
- **Temperatura**: celda coloreada (escala frío→calor) más el valor en °C.
- **Viento**: flecha SVG rotada `dirección + 180°` (el dato es *de dónde viene*
  el viento; la flecha apunta *hacia dónde sopla*).

---

## 4. Trayectorias superpuestas

La tabla del drawer permite ver **varias trayectorias a la vez** para
correlacionarlas con el mapa de calor:

- La **casilla** de la primera columna muestra u oculta esa trayectoria sin
  mover la vista. La **fila** completa la muestra *y* encuadra el mapa sobre ella.
- La **casilla de la cabecera** marca o desmarca **todas** las filas de la tabla
  de una vez (`toggleAllTrajectories`): las trayectorias se dibujan por tandas
  (`BULK_BATCH`) sin tope de cantidad, hasta cubrir todo el resultado filtrado.
  Es tri-estado: marcada si están todas, "mixed" si solo algunas, y se
  deshabilita visualmente cuando la tabla está vacía.
- Cada trayectoria toma un color de una paleta de 10 (`TRAJ_COLORS`, asignada
  por turnos). El mismo color pinta la casilla y una franja en el borde de la
  fila: la correlación mapa ↔ tabla es inmediata.
- La cabecera del drawer indica cuántas hay dibujadas y ofrece **Limpiar mapa**.
- Todas cuelgan de una única capa `trayectorias`, así que se pueden ocultar en
  bloque desde el control de capas **sin perder la selección**. Si el usuario
  pide dibujar una con la capa apagada, la capa se reactiva sola (dibujar algo
  invisible sería una acción sin respuesta).
- Al recargar la lista (nuevo filtro) se limpian las trayectorias dibujadas y se
  muestra automáticamente la primera del resultado.

---

## 5. Los filtros gobiernan todo el tablero

La pestaña **Filtros** acota por sitio, anticipación (día 0–7), rango de fechas
de trayectoria, modelo de globo, masa de payload y diámetro de operación
mín/máx. Al aplicar:

1. `/api/simulations?…` repuebla la tabla.
2. `/api/heatmap?…` **con los mismos parámetros** repinta el mapa de calor.
3. Las trayectorias dibujadas se limpian y se enfoca la primera del resultado.

Bajo el formulario, una nota confirma el recuento —"Mapa de calor: 343
aterrizaje(s) en 59 celda(s) con los filtros actuales"— para que no quede duda
de que el calor y la tabla hablan del mismo subconjunto. Sin filtros, la nota
indica "(histórico completo)" y el servidor responde desde el cache.

El parámetro de URL `?site=<nickname>` preselecciona el sitio y centra el mapa
en él; es la forma de enlazar a un sitio concreto desde fuera.

### La tabla viene paginada

`/api/simulations` devuelve como mucho **500 filas** (las más recientes) y el
total real en la cabecera `X-Total-Count`. Cuando hay más, el contador del
drawer muestra "500 de 1828" y bajo la tabla aparece un aviso invitando a
acotar con los filtros. El recorte es **solo visual**: el mapa de calor y la
pestaña AAC siguen calculándose sobre el subconjunto completo, así que las
estadísticas nunca describen media tabla. Con la malla completa el histórico
crece ~400 filas/día; pintarlas todas en el DOM en cada recarga era lo que
volvía lenta la vista.

---

## 6. Panel de fiabilidad

Dos modos sobre `/api/prediction_accuracy` (ver `docs/data.md` y el código de
`storage.get_prediction_accuracy*`):

- **Calcular fiabilidad** — para un sitio y una fecha de trayectoria: barras y
  tabla con el desvío en km/nm de cada día de anticipación respecto a la
  predicción del mismo día. Si aún no existe la referencia del día 0, se explica
  en vez de mostrar un panel vacío.
- **Resumen del sitio** — agrega todas las fechas del sitio: muestras, mediana,
  p90 y máximo por día de anticipación.

Todo el texto que viene del servidor se escapa con `escHtml` antes de
inyectarse.

---

## 7. Panel AAC (cumplimiento regulatorio)

La regulación AAC exige que el aterrizaje caiga dentro de un **radio máximo**
(5 nm) alrededor del punto de lanzamiento. La pestaña **AAC** evalúa el
cumplimiento sobre el histórico simulado vía
`/api/sites/<nickname>/compliance` (`storage.get_radius_compliance`):

- **Entrada**: sitio, período de trayectoria (desde/hasta, opcional) y radio en
  nm (5 por defecto). El sitio lo fija la URL; el resto son los mismos filtros
  de período de `/api/simulations`.
- **Salida**: muestra (n), estadística de la distancia lanzamiento→aterrizaje
  (mín/mediana/media/p90/máx), conteo y porcentaje dentro/fuera del radio,
  **probabilidad de salir del radio con intervalo de confianza 95 %**
  (intervalo de Wilson, definido también en p=0 y p=1; se omite con muestra
  < 10), desglose por anticipación (day_offset) y el **peor caso** con botón
  para dibujarlo en el mapa.
- Una barra apilada verde/rojo resume la proporción dentro/fuera del radio.
- El texto cierra con una nota metodológica: es una estimación basada en el
  histórico de simulaciones (GFS/Tawhiri), no un análisis operacional.

El círculo de radio (capa “Radio AAC”, §3) usa el mismo valor regulatorio de
5 nm; el radio de la evaluación es ajustable sin tocar la capa.

---

## 8. Alta de sitios desde el mapa

En la pestaña **Nuevo punto**: clic en el mapa (o coordenadas a mano) fija un
pin pulsante; se eligen globo, gas, masa de payload, objetivo (altitud de burst
o tasa de ascenso) y diámetro de paracaídas. Al guardar, el servidor calcula la
física, persiste el sitio y **simula de inmediato** la malla de días/horas; la
respuesta muestra ascenso, burst, descenso y neck lift calculados, y el tablero
se refresca entero sin recargar la página.

El catálogo de globos del desplegable viene de `/api/balloons`, agrupado por
fabricante y ordenado por masa.

---

## 9. Adaptación a pantallas pequeñas

Por debajo de 760 px:

- La barra superior pasa a **rejilla**: marca y botón "i" en la primera fila, y
  los chips en una tira que se desliza horizontalmente (en lugar de tres bloques
  apilados que se comían media pantalla).
- El panel lateral ocupa el ancho completo desde abajo y se controla con un
  **botón flotante** circular fijo abajo a la derecha.
- El control de capas arranca **colapsado** (se toca para abrir); en escritorio
  arranca desplegado.
- El drawer de simulaciones arranca plegado para liberar el mapa.

---

## 10. Dónde tocar cada cosa

| Quiero… | Archivo · símbolo |
|---|---|
| Añadir o quitar una capa de datos | `dashboard.js` · constante `OVERLAYS` |
| Cambiar qué capas se ven al abrir | `dashboard.js` · tercer campo de `OVERLAYS` |
| Cambiar el radio regulatorio AAC | `dashboard.js` · `AAC_RADIUS_NM` (capa) y radio por defecto del panel |
| Añadir un tipo de mapa base | `dashboard.js` · `baseLayers` |
| Cambiar los colores de lluvia/temperatura | `dashboard.js` · `precipColor` / `tempColor` |
| Cambiar la paleta de trayectorias | `dashboard.js` · `TRAJ_COLORS` |
| Añadir un filtro nuevo | `dashboard.html` (campo) + `dashboard.js` · `buildFilterParams` + `app.py` · `simulation_filters` + `storage._build_where` |
| Cambiar cuántas filas trae la tabla | `dashboard.js` · `PAGE_SIZE` + `app.py` · `DEFAULT_SIM_LIMIT` |
| Ajustar las métricas AAC | `storage.py` · `get_radius_compliance` + `dashboard.js` · `renderAacCompliance` |
| Retocar el tema | `dashboard.css` · variables de `:root` |
| Cambiar la marca | `static/favicon.svg` |
