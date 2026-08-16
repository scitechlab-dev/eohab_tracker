"""Utilidades compartidas por los tests.

Dos piezas:

* `DataDirTestCase` — apunta `storage` (y el cache del heatmap) a un directorio
  temporal, de modo que ningún test toque `site_monitor/data/`. Es lo que
  permite ejecutar la suite en la Pi de producción sin miedo.
* `fake_tawhiri_response()` — la forma exacta de la respuesta de Tawhiri, para
  no depender del motor real (ni de la red) en los tests.
"""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lib import heatmap, storage  # noqa: E402

# Sitio de referencia (El Salvador) con todos los campos requeridos.
SITE = {
    "latitude": 13.555184,
    "longitude": -88.430359,
    "launch_altitude": 0.0,
    "balloon_model": "k1500",
    "gas": "he",
    "payload_mass_g": 2900.0,
    "target_mode": "burst_altitude",
    "target_value": 30000.0,
    "parachute_diameter_m": 1.2,
    "ascent_rate": 6.385,
    "burst_altitude": 30000.0,
    "descent_rate": 7.223,
    "neck_lift_g": 5665.5,
}

DATASET = "2026-08-15T18:00:00Z"


def fake_tawhiri_response(landing_lat=13.60, landing_lon=-88.40, points=3):
    """Respuesta mínima con la estructura real de Tawhiri: dos etapas
    (ascent/descent) y la longitud en [0, 360) como la devuelve el motor."""
    start = datetime(2026, 8, 16, 12, 0, tzinfo=timezone.utc)

    def point(i, lat, lon, alt):
        return {
            "datetime": (start + timedelta(minutes=10 * i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "latitude": lat,
            "longitude": lon % 360,   # Tawhiri usa [0, 360)
            "altitude": alt,
        }

    ascent = [point(i, 13.555184, -88.430359, 1000 * i) for i in range(points)]
    descent = [point(points + i, landing_lat, landing_lon, 30000 - 15000 * i)
               for i in range(points)]
    return {"prediction": [
        {"stage": "ascent", "trajectory": ascent},
        {"stage": "descent", "trajectory": descent},
    ]}


class DataDirTestCase(unittest.TestCase):
    """Redirige todo el almacenamiento a un directorio temporal por test."""

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="eohab-test-")
        self._saved = {
            "DATA_DIR": storage.DATA_DIR,
            "DB_FILE": storage.DB_FILE,
            "SITES_FILE": storage.SITES_FILE,
            "SIMULATIONS_DIR": storage.SIMULATIONS_DIR,
            "HEATMAP_FILE": heatmap.HEATMAP_FILE,
        }
        storage.DATA_DIR = self._tmp
        storage.DB_FILE = os.path.join(self._tmp, "simulations.db")
        storage.SITES_FILE = os.path.join(self._tmp, "sites.json")
        storage.SIMULATIONS_DIR = os.path.join(self._tmp, "simulations")
        heatmap.HEATMAP_FILE = os.path.join(self._tmp, "heatmap.json")
        os.makedirs(storage.SIMULATIONS_DIR, exist_ok=True)
        storage.init_db(force=True)   # el esquema se cachea por proceso

    def tearDown(self):
        for key, value in self._saved.items():
            target = heatmap if key == "HEATMAP_FILE" else storage
            setattr(target, key, value)
        storage._schema_ready = False
        shutil.rmtree(self._tmp, ignore_errors=True)

    def save_sim(self, nickname="ZUYAT", site=None, execution="2026-08-16",
                 trajectory="2026-08-16", day_offset=0, launch_hour=12,
                 dataset=DATASET, landing=(13.60, -88.40)):
        """Guarda una simulación con la maquinaria real (CSV incluido)."""
        exec_dt = datetime.fromisoformat(execution).replace(tzinfo=timezone.utc)
        traj_dt = datetime.fromisoformat(trajectory).replace(
            hour=launch_hour, tzinfo=timezone.utc)
        return storage.save_simulation(
            nickname, site or SITE, exec_dt, traj_dt, day_offset, launch_hour,
            fake_tawhiri_response(*landing), dataset,
        )
