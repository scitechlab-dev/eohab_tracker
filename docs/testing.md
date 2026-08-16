# Tests

Suite de **160 tests** en `site_monitor/tests/`, escrita con `unittest` de la
biblioteca estándar: se ejecuta en la Pi tal cual, sin instalar nada
(`pytest` funciona igual si algún día está disponible).

```bash
cd ~/Documents/eohab_tracker/site_monitor

python3 -m unittest discover -s tests -t .          # toda la suite (~0.3 s)
python3 -m unittest discover -s tests -t . -v       # con el nombre de cada caso
python3 -m unittest tests.test_simulate_core        # un módulo
python3 -m unittest tests.test_storage.BuildFilenameTest.test_dos_ciclos_del_mismo_dia_no_comparten_archivo
```

> **Nunca tocan `data/` ni la red.** `tests/support.py` redirige `storage` y el
> cache del heatmap a un directorio temporal por test, y Tawhiri y Open-Meteo
> están siempre simulados. Se pueden correr en producción sin consecuencias.

---

## 1. Criterio: qué se prueba y por qué

El proyecto no falla de forma ruidosa: falla produciendo **números plausibles
pero equivocados**, o dejando de producir datos en silencio. Por eso la suite
se concentra en tres cosas, por orden de riesgo:

1. **Lo que nadie puede verificar a ojo** — física del globo, geodesia,
   percentiles, intervalo de Wilson. Un error aquí no rompe nada: solo mueve
   todas las trayectorias o cambia un veredicto de cumplimiento.
2. **Lo que ya falló una vez** — cada bug encontrado en una revisión deja su
   test de regresión, con el comentario de qué se rompió (§3).
3. **Lo que está expuesto a internet** — las guardas del alta pública, una a
   una (nickname, duplicados, coordenadas, tope de sitios).

Lo que **no** se prueba, deliberadamente: el motor Tawhiri (es un servicio
externo, se simula su contrato incluidos sus mensajes de error), Open-Meteo, y
el JavaScript del dashboard (no hay runner de JS en la Pi; el front se verifica
a mano contra `http://localhost:8002`).

---

## 2. Mapa de la suite

| Archivo | Casos | Qué cubre |
|---|---|---|
| `test_geo.py` | 7 | Haversine (distancias conocidas, simetría, antimeridiano) y conversión a millas náuticas. Es la base de **toda** la estadística. |
| `test_balloon_physics.py` | 16 | Catálogo de globos, perfil de ascenso en sus dos modos (burst y tasa de ascenso, este último resuelve una cúbica), velocidad de descenso, y el rechazo de configuraciones sin solución física. |
| `test_storage.py` | 34 | Nombre de archivo (identidad de la simulación), guardado, clave única, normalización de longitud, filtros, paginación, catálogo de sitios y lectura de CSV (incluido el rechazo de rutas que escapan del directorio). |
| `test_simulate_core.py` | 17 | Recorrido de la malla y sus **dos bordes** (hora ya pasada vs. fuera de la ventana), hora de lanzamiento exacta, propagación de errores reales. |
| `test_accuracy.py` | 18 | Fiabilidad por anticipación: elección del baseline (12Z canónica), cálculo del desvío, agregación por `day_offset`, percentil 90. |
| `test_compliance.py` | 13 | Cumplimiento AAC: clasificación dentro/fuera del radio, estadística de distancias, desglose por anticipación, peor caso e intervalo de Wilson. |
| `test_weather.py` | 11 | Cliente de Open-Meteo: traducción de la respuesta, malla sobre el recuadro de El Salvador y degradación limpia cuando el proveedor falla. |
| `test_api.py` | 33 | Contrato HTTP completo: vistas, catálogos, alta pública con todas sus guardas, paginación con `X-Total-Count`, fiabilidad, cumplimiento y clima. |

---

## 3. Tests de regresión (bugs reales)

Cada uno documenta en su nombre y comentario qué se rompió:

| Test | Bug que impide que vuelva |
|---|---|
| `test_simulate_core.BordePasadoTest` | Tawhiri usa el mismo mensaje para "fuera de la ventana" y "esa hora ya pasó"; tratar el segundo como fin de la malla dejaba en **cero** la mitad de las corridas de cron, sin error visible. |
| `test_storage.test_dos_ciclos_del_mismo_dia_no_comparten_archivo` | Sin el ciclo NOAA en el nombre del CSV, el segundo ciclo del día sobrescribía la trayectoria del primero. |
| `test_storage.test_la_hora_de_lanzamiento_es_exacta` | Los minutos y segundos del lanzamiento se heredaban de la hora del cron: "12Z" era en realidad 12:40:01Z y cambiaba entre corridas. |
| `test_api.test_no_sobrescribe_un_sitio_existente` | El alta pública permitía pisar las coordenadas de un sitio real reutilizando su nickname. |
| `test_api.test_rechaza_nicknames_peligrosos` | El nickname entra en el nombre del CSV: no puede contener rutas. |
| `test_storage.test_repetir_la_misma_simulacion_es_idempotente` | Re-simular el mismo ciclo debe actualizar, no duplicar. |
| `test_storage.test_normaliza_la_longitud_a_menos_180_180` | Tawhiri devuelve longitudes en [0, 360); guardarlas sin normalizar pone los aterrizajes en el Pacífico. |
| `test_weather.test_una_sola_fila_o_columna_no_divide_entre_cero` | La malla de clima dividía entre `nx-1`: con una sola columna reventaba. |

---

## 4. Cómo añadir un test

Los que tocan datos heredan de `DataDirTestCase` y usan su helper `save_sim()`,
que guarda una simulación completa (fila + CSV) con la maquinaria real:

```python
from tests.support import DataDirTestCase

class MiTest(DataDirTestCase):
    def test_algo(self):
        self.save_sim(nickname="ZUYAT", day_offset=2, launch_hour=12,
                      landing=(13.70, -88.40), dataset="2026-08-14T12:00:00Z")
        ...
```

Para simular a Tawhiri sin red, `tests/test_simulate_core.FakeTawhiri`
reproduce su contrato **incluidos sus mensajes de error de borde**, verificados
contra el motor real en ejecución.

Regla al arreglar un bug: **primero el test que lo reproduce**, y en el
comentario, qué consecuencia tenía en producción.
