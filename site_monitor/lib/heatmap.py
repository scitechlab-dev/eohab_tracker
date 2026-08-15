"""
Mapa de calor de zonas de aterrizaje.

Agrega los puntos de aterrizaje (landing_lat/landing_lon) de todas las
simulaciones en celdas de rejilla y cuenta cuántas caen en cada una. El
resultado se cachea en data/heatmap.json y se recalcula cada vez que se generan
nuevas simulaciones (al correr el cron `simulate.py` o al dar de alta un sitio).

El front lo dibuja como una capa Leaflet.heat: las zonas donde más globos
aterrizan se ven "más calientes".
"""
import json
import os
from collections import Counter

from . import storage

# Tamaño de celda en grados para agrupar aterrizajes (~5.5 km en latitud).
CELL_DEG = 0.05

HEATMAP_FILE = os.path.join(storage.DATA_DIR, "heatmap.json")


def compute(cell_deg=CELL_DEG):
    """Agrega los aterrizajes en celdas y devuelve {points, max, count, cells}.
    `points` = lista de [lat, lon, peso] (peso = nº de aterrizajes en la celda)."""
    counter = Counter()
    for sim in storage.query_simulations():
        lat, lon = sim.get("landing_lat"), sim.get("landing_lon")
        if lat is None or lon is None:
            continue
        key = (round(lat / cell_deg) * cell_deg, round(lon / cell_deg) * cell_deg)
        counter[key] += 1

    points = [[round(lat, 4), round(lon, 4), count] for (lat, lon), count in counter.items()]
    max_weight = max((p[2] for p in points), default=0)
    return {
        "points": points,
        "max": max_weight,
        "count": sum(counter.values()),
        "cells": len(points),
        "cell_deg": cell_deg,
    }


def rebuild_cache():
    """Recalcula y guarda heatmap.json de forma atómica. Devuelve los datos."""
    data = compute()
    os.makedirs(storage.DATA_DIR, exist_ok=True)
    tmp = HEATMAP_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, HEATMAP_FILE)  # reemplazo atómico: nunca deja el archivo a medias
    return data


def load_cache():
    """Lee el cache; si no existe o está corrupto, lo reconstruye al vuelo."""
    try:
        with open(HEATMAP_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return rebuild_cache()
