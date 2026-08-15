"""
Física de globo/paracaídas para HAB, portada de leaflet_predictor/js/calc/calc.js
(el burst calculator de CUSF/SondeHub) y de los datos de
leaflet_predictor/index.html (líneas 195-224, 298-312).
"""
import math

import numpy as np

# Densidad de gas a las mismas condiciones de referencia que RHO_A (kg/m3).
GAS_DENSITY = {
    "he": 0.1786,   # Helio
    "h": 0.0899,    # Hidrógeno
    "ch4": 0.6672,  # Metano
}

# Constantes por defecto del calculador original (index.html L308-312).
RHO_A = 1.2050      # Densidad del aire a nivel de lanzamiento (kg/m3)
ADM = 7238.3        # Constante del modelo de densidad atmosférica
GA = 9.80665        # Gravedad (m/s2)

DEFAULT_PARACHUTE_CD = 0.8  # Paracaídas tipo dome/redondo estándar


def _balloon(code, manufacturer, label, burst_diameter_m, drag_coefficient):
    mass_g = int(code[1:])
    return code, {
        "manufacturer": manufacturer,
        "label": label,
        "mass_g": mass_g,
        "burst_diameter_m": burst_diameter_m,
        "drag_coefficient": drag_coefficient,
    }


# (diametro de burst, Cd) por código — calc.js find_bd()/find_cd().
_KAYMONT = [
    ("k50", 0.88, 0.25), ("k100", 1.96, 0.25), ("k150", 2.52, 0.25),
    ("k200", 3.00, 0.25), ("k300", 3.78, 0.25), ("k350", 4.12, 0.25),
    ("k600", 6.02, 0.30), ("k800", 7.00, 0.30), ("k1000", 7.86, 0.30),
    ("k1200", 8.63, 0.25), ("k1500", 9.44, 0.25), ("k1600", 9.71, 0.25),
    ("k1800", 9.98, 0.25), ("k2000", 10.54, 0.25), ("k3000", 13.00, 0.25),
    ("k4000", 15.06, 0.25),
]
_HWOYEE = [
    # h100 no tiene Cd en el original (calc.js); se usa 0.25 por consistencia
    # con el resto de globos pequeños de la serie (h200..h500 = 0.25).
    ("h100", 2.00, 0.25), ("h200", 2.97, 0.25), ("h300", 4.30, 0.25),
    ("h350", 4.80, 0.25), ("h500", 5.80, 0.25), ("h600", 6.50, 0.30),
    ("h750", 6.90, 0.30), ("h800", 7.00, 0.30), ("h1000", 8.00, 0.30),
    ("h1200", 9.10, 0.25), ("h1600", 10.00, 0.25), ("h2000", 11.00, 0.25),
    ("h3000", 12.00, 0.25),
]
_PAWAN = [
    ("p1200", 8.0, 0.25),
]

BALLOON_DB = {}
for code, bd, cd in _KAYMONT:
    BALLOON_DB.update([_balloon(code, "Kaymont", f"Kaymont {code[1:]}", bd, cd)])
for code, bd, cd in _HWOYEE:
    BALLOON_DB.update([_balloon(code, "Hwoyee", f"Hwoyee {code[1:]}", bd, cd)])
for code, bd, cd in _PAWAN:
    BALLOON_DB.update([_balloon(code, "PAWAN", f"PAWAN {code[1:]}", bd, cd)])


def balloon_label(balloon_code):
    """Etiqueta usada en el nombre de archivo (campo BALLOONMASS), ej. KAYMONT1500."""
    info = BALLOON_DB.get(balloon_code)
    if info is None:
        raise ValueError(
            f"Modelo de globo desconocido: {balloon_code!r}. "
            f"Debe ser un código válido (ej. 'k1500'), no una etiqueta."
        )
    return f"{info['manufacturer'].upper()}{info['mass_g']}"


def _positive_real_root(coeffs):
    roots = np.roots(coeffs)
    candidates = [r.real for r in roots if abs(r.imag) < 1e-6 and r.real > 0]
    if not candidates:
        raise ValueError("No existe una configuración física válida para esos parámetros (sin raíz real positiva).")
    return float(min(candidates))


def compute_ascent_profile(balloon_code, gas, payload_mass_g, target_mode, target_value):
    """
    target_mode: "burst_altitude" o "ascent_rate". target_value es el valor
    objetivo correspondiente (metros o m/s). Devuelve ascent_rate, burst_altitude,
    neck_lift_g, launch_volume_m3, time_to_burst_min.
    """
    if balloon_code not in BALLOON_DB:
        raise ValueError(f"Globo desconocido: {balloon_code}")
    if gas not in GAS_DENSITY:
        raise ValueError(f"Gas desconocido: {gas}")

    info = BALLOON_DB[balloon_code]
    bd = info["burst_diameter_m"]
    cd = info["drag_coefficient"]
    mb = info["mass_g"] / 1000.0
    mp = payload_mass_g / 1000.0
    rho_g = GAS_DENSITY[gas]
    rho_a = RHO_A

    burst_volume = (4.0 / 3.0) * math.pi * (bd / 2.0) ** 3

    if target_mode == "burst_altitude":
        tba = float(target_value)
        if not (10000 <= tba <= 40000):
            raise ValueError("Altitud de burst fuera de rango razonable (10000-40000 m).")
        launch_volume = burst_volume * math.exp(-tba / ADM)
        launch_radius = ((3 * launch_volume) / (4 * math.pi)) ** (1.0 / 3.0)
    elif target_mode == "ascent_rate":
        tar = float(target_value)
        if not (0 < tar <= 10):
            raise ValueError("Tasa de ascenso fuera de rango razonable (0-10 m/s).")
        a = GA * (rho_a - rho_g) * (4.0 / 3.0) * math.pi
        b = -0.5 * tar ** 2 * cd * rho_a * math.pi
        c = 0.0
        d = -(mp + mb) * GA
        launch_radius = _positive_real_root([a, b, c, d])
    else:
        raise ValueError(f"target_mode inválido: {target_mode}")

    launch_area = math.pi * launch_radius ** 2
    launch_volume = (4.0 / 3.0) * math.pi * launch_radius ** 3
    density_difference = rho_a - rho_g
    gross_lift = launch_volume * density_difference
    neck_lift_g = (gross_lift - mb) * 1000
    total_mass = mp + mb
    free_lift = (gross_lift - total_mass) * GA

    if free_lift <= 0 or launch_volume >= burst_volume:
        raise ValueError("Altitud inalcanzable para esta configuración (sustentación insuficiente).")

    ascent_rate = math.sqrt(free_lift / (0.5 * cd * launch_area * rho_a))
    volume_ratio = launch_volume / burst_volume
    burst_altitude = -ADM * math.log(volume_ratio)
    time_to_burst_min = (burst_altitude / ascent_rate) / 60.0

    return {
        "ascent_rate": round(ascent_rate, 3),
        "burst_altitude": round(burst_altitude, 1),
        "neck_lift_g": round(neck_lift_g, 1),
        "launch_volume_m3": round(launch_volume, 3),
        "time_to_burst_min": round(time_to_burst_min, 1),
    }


def compute_descent_rate(payload_mass_g, parachute_diameter_m, cd=DEFAULT_PARACHUTE_CD):
    """Velocidad terminal del paracaídas (m/s), de referencia a nivel de RHO_A."""
    if parachute_diameter_m <= 0:
        raise ValueError("El diámetro del paracaídas debe ser positivo.")
    m = payload_mass_g / 1000.0
    area = math.pi * (parachute_diameter_m / 2.0) ** 2
    return round(math.sqrt((2 * m * GA) / (RHO_A * cd * area)), 3)
