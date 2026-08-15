# Física del proyecto

Este documento explica **cómo se calcula cada cosa**. La implementación vive en
`site_monitor/lib/balloon_physics.py` (portada del *burst calculator* de
CUSF/SondeHub, `leaflet_predictor/js/calc/calc.js`) y `site_monitor/lib/geo.py`.
El motor de **trayectoria** propiamente (advección por viento) lo resuelve
Tawhiri; aquí se describe su modelo conceptualmente y se documenta lo que calcula
**nuestro** código: el perfil de vuelo (ascenso, burst, descenso) y métricas
geográficas.

---

## 0. Notación y constantes

| Símbolo | Código | Valor | Significado |
|---|---|---|---|
| ρₐ | `RHO_A` | 1.2050 kg/m³ | Densidad del aire a nivel de lanzamiento (referencia) |
| ρ_g | `GAS_DENSITY[gas]` | He 0.1786 · H₂ 0.0899 · CH₄ 0.6672 kg/m³ | Densidad del gas de relleno |
| g | `GA` | 9.80665 m/s² | Aceleración de la gravedad |
| H | `ADM` | 7238.3 m | **Altura de escala** del modelo atmosférico isotérmico |
| C_d | `drag_coefficient` | 0.25–0.30 (globo) · 0.8 (paracaídas) | Coeficiente de arrastre |
| d_b | `burst_diameter_m` | por modelo | Diámetro del globo al estallar |
| m_b | `mass_g`/1000 | por modelo | Masa del globo (kg) |
| m_p | `payload_mass_g`/1000 | entrada | Masa de la carga útil (kg) |

Cada modelo de globo (Kaymont, Hwoyee, PAWAN) aporta su `(d_b, C_d)` calibrados,
tomados del calculador original CUSF. La base está en `BALLOON_DB`.

---

## 1. Volumen de burst

El globo estalla a un diámetro fijo `d_b` (propiedad del látex). Su volumen al
estallar es una esfera:

```
V_burst = (4/3)·π·(d_b/2)³
```

---

## 2. Modelo atmosférico (expansión del globo con la altitud)

Se usa un modelo **isotérmico** de atmósfera: la densidad del aire decae
exponencialmente con la altura con escala `H = 7238.3 m`. Como el globo mantiene
una masa de gas constante, **su volumen crece** en proporción inversa a la
densidad ambiente:

```
V(z) = V_lanzamiento · exp(z / H)
```

Equivalentemente, a un volumen dado le corresponde una altitud:

```
z = H · ln( V / V_lanzamiento )
```

El **burst** ocurre cuando `V(z) = V_burst`, de donde sale la altitud de
estallido (sección 4).

---

## 3. Dos modos de cálculo del perfil (`compute_ascent_profile`)

El usuario fija **una** de dos metas y el sistema deriva el resto:

- `target_mode = "burst_altitude"` → conozco la altitud de burst deseada, calculo
  el volumen (y por tanto el llenado) necesario.
- `target_mode = "ascent_rate"` → conozco la velocidad de ascenso deseada, calculo
  el llenado que la produce.

### 3a. Modo "altitud de burst objetivo"

Dada la altitud objetivo `z_b` (validada a 10 000–40 000 m), el volumen de
lanzamiento que estalla justo a esa altura sale de invertir el modelo atmosférico:

```
V_lanzamiento = V_burst · exp( −z_b / H )
r_lanzamiento = ( 3·V_lanzamiento / (4π) )^(1/3)
```

### 3b. Modo "tasa de ascenso objetivo"

Dada la velocidad de ascenso deseada `v_a` (0–10 m/s), se busca el radio de
lanzamiento `r` que equilibra **empuje neto = arrastre** a esa velocidad. El
balance de fuerzas en ascenso estacionario es:

```
Empuje neto:  g·(ρₐ − ρ_g)·(4/3)π·r³  −  (m_p + m_b)·g
Arrastre:     ½·v_a²·C_d·ρₐ·(π·r²)
```

Igualándolos y ordenando en `r` se obtiene una **cúbica**:

```
a·r³ + b·r² + 0·r + d = 0
   a =  g·(ρₐ − ρ_g)·(4/3)π
   b = −½·v_a²·C_d·ρₐ·π
   d = −(m_p + m_b)·g
```

Se resuelve con `numpy.roots` y se toma la **menor raíz real positiva**
(`_positive_real_root`). De `r` salen el área `A = π·r²` y el volumen
`V = (4/3)π·r³`.

---

## 4. Magnitudes derivadas del perfil

Con el radio/volumen de lanzamiento ya conocido (por cualquiera de los dos modos):

**Sustentación bruta** (masa de aire desplazada menos masa del gas, en kg):

```
gross_lift = V_lanzamiento · (ρₐ − ρ_g)
```

**Neck lift** (lo que "tira" el globo medido en el cuello, en gramos — lo que se
mide al llenar):

```
neck_lift_g = (gross_lift − m_b) · 1000
```

**Sustentación libre** (fuerza neta hacia arriba, en newtons):

```
free_lift = (gross_lift − (m_p + m_b)) · g
```

Si `free_lift ≤ 0` o `V_lanzamiento ≥ V_burst`, la configuración **no es viable**
(no despega o ya estaría reventado) y se lanza un error.

**Tasa de ascenso** (velocidad terminal de subida; empuje neto = arrastre):

```
v_a = sqrt( free_lift / (½·C_d·A·ρₐ) )
```

**Altitud de burst** (cuando el volumen alcanza `V_burst`):

```
z_b = −H · ln( V_lanzamiento / V_burst )
```

**Tiempo hasta el burst** (ascenso a velocidad ≈ constante):

```
t_burst = (z_b / v_a) / 60     [minutos]
```

---

## 5. Velocidad de descenso bajo paracaídas (`compute_descent_rate`)

Tras el burst, la carga cae frenada por el paracaídas. Se modela su **velocidad
terminal** (peso = arrastre), de referencia a densidad `ρₐ`:

```
A_par = π·(d_par/2)²
v_d   = sqrt( 2·m_p·g / (ρₐ·C_d·A_par) )
```

Con `C_d = 0.8` por defecto (paracaídas tipo domo). Así, el usuario **no** tiene
que adivinar la velocidad de descenso: se estima a partir del diámetro del
paracaídas y la masa de la carga.

> **Nota.** Tanto `v_a` como `v_d` se calculan a la densidad de referencia ρₐ.
> Son los valores que se entregan a Tawhiri como `ascent_rate`/`descent_rate`.
> Tawhiri internamente modela cómo varían con la altitud real durante el vuelo.

---

## 6. El modelo de trayectoria (Tawhiri)

Nuestro código entrega a Tawhiri el **punto de lanzamiento**, la **tasa de
ascenso**, la **altitud de burst** y la **tasa de descenso**. Tawhiri resuelve la
trayectoria así (modelo determinista, no Monte-Carlo):

1. **Ascenso**: el globo sube a `ascent_rate` ~constante mientras es **advectado
   horizontalmente por el campo de viento GFS** (interpolado en espacio/tiempo)
   en cada nivel de presión.
2. **Burst**: a `burst_altitude` el globo estalla.
3. **Descenso**: la carga cae; su velocidad sigue el modelo de paracaídas
   (terminal, dependiente de la densidad del aire con la altura), de nuevo
   advectada por el viento GFS.

La salida es una **polilínea** de puntos `(datetime, lat, lon, altitude)` en dos
etapas (`ascent`, `descent`). El último punto es el **aterrizaje**.

> El viento es lo que hace que cada dataset NOAA produzca una trayectoria
> distinta: por eso se re-simula en cada ciclo y para varios días (ver
> `docs/data.md`, comparación por anticipación).

---

## 7. Métricas geográficas (`geo.py`)

**Distancia sobre la esfera** (Haversine), radio terrestre `R = 6371 km`:

```
a = sin²(Δφ/2) + cos φ₁ · cos φ₂ · sin²(Δλ/2)
d = 2·R·asin( sqrt(a) )            [km]
```

**Diámetro de operación** (distancia lanzamiento→aterrizaje), reportado en
**millas náuticas** (1 nm = 1.852 km):

```
diameter_nm = haversine_km(lanzamiento, aterrizaje) / 1.852
```

Es el indicador clave de "alcance" de un lanzamiento, usado en los filtros del
dashboard y como base para futuros análisis de riesgo (ver `docs/roadmap.md`).

---

## 8. Resumen de entradas → salidas

| Entra | Cómo | Sale |
|---|---|---|
| Modelo de globo | `BALLOON_DB` | d_b, C_d, m_b |
| Gas | `GAS_DENSITY` | ρ_g |
| Masa de carga + (altitud burst **o** tasa ascenso) | §3 | r/V de lanzamiento |
| r/V de lanzamiento | §4 | ascent_rate, burst_altitude, neck_lift, t_burst |
| Masa de carga + diámetro de paracaídas | §5 | descent_rate |
| Sitio + perfil + fecha | Tawhiri (§6) | trayectoria (CSV) |
| Lanzamiento + aterrizaje | §7 | diámetro de operación (nm) |
