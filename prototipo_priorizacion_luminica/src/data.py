from __future__ import annotations

from math import asin, atan2, cos, degrees, radians, sin, sqrt
from pathlib import Path
import re

import pandas as pd


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = radians(lat1), radians(lat2)
    dphi = radians(lat2 - lat1)
    dlambda = radians(lon2 - lon1)
    a = sin(dphi / 2) ** 2 + cos(p1) * cos(p2) * sin(dlambda / 2) ** 2
    return 2 * r * asin(sqrt(a))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = radians(lat1), radians(lat2)
    dlambda = radians(lon2 - lon1)
    y = sin(dlambda) * cos(p2)
    x = cos(p1) * sin(p2) - sin(p1) * cos(p2) * cos(dlambda)
    return (degrees(atan2(y, x)) + 360.0) % 360.0


def _parse_period_from_source(value: str) -> tuple[str | None, str | None]:
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", str(value))
    return (dates[0], dates[1]) if len(dates) >= 2 else (None, None)


def load_zones(path_or_buffer) -> pd.DataFrame:
    """Carga datos territoriales independientes del sitio receptor."""
    df = pd.read_csv(path_or_buffer)
    rename = {
        "avg_rad": "radiance",
        "centroid_lat": "latitude",
        "centroid_lon": "longitude",
    }
    df = df.rename(columns={k: v for k, v in rename.items() if k in df.columns})

    if "data_source" not in df.columns:
        df["data_source"] = "archivo_usuario"
    if "period_start" not in df.columns or "period_end" not in df.columns:
        periods = [_parse_period_from_source(x) for x in df["data_source"]]
        if "period_start" not in df.columns:
            df["period_start"] = [p[0] for p in periods]
        if "period_end" not in df.columns:
            df["period_end"] = [p[1] for p in periods]
    return df


def default_data_path() -> Path:
    """Ruta de datos resuelta respecto de la carpeta del proyecto, no del cwd."""
    project_root = Path(__file__).resolve().parents[1]
    regional = project_root / "data" / "viirs_coquimbo.csv"
    if regional.exists():
        return regional
    return project_root / "data" / "viirs_tololo.csv"
