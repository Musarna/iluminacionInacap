from __future__ import annotations

import os
from dataclasses import dataclass

# Modelo final del MVP.
MODEL_VERSION = "duriscoe-screening-v3"
DISTANCE_MODEL = "Duriscoe et al. (2018) - exponente variable con distancia"
DEFAULT_ALPHA = 2.5  # compatibilidad con trazabilidad histórica; no se usa como exponente fijo.
DEFAULT_CELL_KM = 5.0
DEFAULT_SPATIAL_SCALE_KM = 0.0  # el modelo final usa distancia real, sin piso artificial.

# Topografía final: NASADEM se usa como diagnóstico geométrico de screening.
# No se convierte el relieve en un porcentaje de atenuación radiativa no calibrado.

DEFAULT_SITE_ID = "tololo"

# Catálogo inicial de sitios receptores. La misma grilla regional se analiza para cada sitio.
SITE_CATALOG = (
    {
        "site_id": "tololo",
        "name": "Cerro Tololo",
        "latitude": -30.1777778,
        "longitude": -70.8034972,
        "elevation_m": 2200.0,
    },
    {
        "site_id": "gemini_south",
        "name": "Gemini South (Cerro Pachón)",
        "latitude": -30.2407500,
        "longitude": -70.7366933,
        "elevation_m": 2722.0,
    },
    {
        "site_id": "la_silla",
        "name": "Observatorio La Silla",
        "latitude": -29.2611667,
        "longitude": -70.7313333,
        "elevation_m": 2400.0,
    },
    {
        "site_id": "mamalluca",
        "name": "Observatorio Cerro Mamalluca",
        "latitude": -30.0000000,
        "longitude": -70.6833333,
        "elevation_m": 1100.0,
    },
    {
        "site_id": "collowara",
        "name": "Observatorio Collowara",
        "latitude": -30.2501300,
        "longitude": -71.0631400,
        "elevation_m": 1300.0,
    },
    {
        "site_id": "cruz_del_sur",
        "name": "Observatorio Cruz del Sur",
        "latitude": -31.2008600,
        "longitude": -71.0002100,
        "elevation_m": 1400.0,
    },
)

# Compatibilidad con código previo.
TOLOLO_LAT = next(s["latitude"] for s in SITE_CATALOG if s["site_id"] == "tololo")
TOLOLO_LON = next(s["longitude"] for s in SITE_CATALOG if s["site_id"] == "tololo")
DEFAULT_SITE_NAME = next(s["name"] for s in SITE_CATALOG if s["site_id"] == DEFAULT_SITE_ID)


def site_spec(site_id: str) -> dict:
    for site in SITE_CATALOG:
        if site["site_id"] == site_id:
            return dict(site)
    raise KeyError(f"Sitio no reconocido: {site_id}")


@dataclass(frozen=True)
class Settings:
    database_url: str | None

    @property
    def database_enabled(self) -> bool:
        return bool(self.database_url)


def _streamlit_secret(name: str) -> str | None:
    try:
        import streamlit as st
        value = st.secrets.get(name)
        return str(value) if value else None
    except Exception:
        return None


def get_settings() -> Settings:
    database_url = os.getenv("DATABASE_URL") or _streamlit_secret("DATABASE_URL")
    return Settings(database_url=database_url)
