from __future__ import annotations

from math import atan2, cos, degrees, radians, sin
from typing import Iterable

from src.data import haversine_km


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Azimut inicial desde (lat1, lon1) hacia (lat2, lon2), 0=N, 90=E."""
    p1, p2 = radians(lat1), radians(lat2)
    dlambda = radians(lon2 - lon1)
    y = sin(dlambda) * cos(p2)
    x = cos(p1) * sin(p2) - sin(p1) * cos(p2) * cos(dlambda)
    return (degrees(atan2(y, x)) + 360.0) % 360.0


def elevation_angle_deg(
    horizontal_distance_km: float,
    source_elevation_m: float | None,
    target_elevation_m: float | None,
) -> float | None:
    """Ángulo vertical aproximado desde la fuente hacia el receptor."""
    if source_elevation_m is None or target_elevation_m is None:
        return None
    horizontal_m = max(float(horizontal_distance_km) * 1000.0, 1.0)
    return degrees(atan2(float(target_elevation_m) - float(source_elevation_m), horizontal_m))


def terrain_screening_from_profile(
    fractions: Iterable[float],
    terrain_elevations_m: Iterable[float],
    *,
    source_elevation_m: float,
    target_elevation_m: float,
    total_distance_km: float,
) -> tuple[float, float]:
    """Screening geométrico de un perfil DEM fuente→receptor.

    Retorna:
      - barrera máxima (m) por sobre la línea recta fuente-receptor;
      - ángulo máximo de screening (grados) por sobre el ángulo directo al receptor.

    Un valor positivo indica que alguna muestra del terreno cruza la línea de
    visión geométrica. La métrica no estima cuánto skyglow atmosférico queda
    bloqueado: describe solamente la geometría del relieve.
    """
    total_m = max(float(total_distance_km) * 1000.0, 1.0)
    direct_angle = degrees(
        atan2(float(target_elevation_m) - float(source_elevation_m), total_m)
    )

    max_barrier = 0.0
    max_excess_angle = 0.0
    for t, terrain in zip(fractions, terrain_elevations_m):
        tt = min(max(float(t), 0.0), 1.0)
        if tt <= 0.0 or tt >= 1.0:
            continue

        line_elev = float(source_elevation_m) + tt * (
            float(target_elevation_m) - float(source_elevation_m)
        )
        barrier = float(terrain) - line_elev
        max_barrier = max(max_barrier, barrier)

        horizontal_m = max(tt * total_m, 1.0)
        terrain_angle = degrees(
            atan2(float(terrain) - float(source_elevation_m), horizontal_m)
        )
        max_excess_angle = max(max_excess_angle, terrain_angle - direct_angle)

    return max(0.0, max_barrier), max(0.0, max_excess_angle)


def terrain_barrier_from_profile(
    fractions: Iterable[float],
    terrain_elevations_m: Iterable[float],
    *,
    source_elevation_m: float,
    target_elevation_m: float,
) -> float:
    """Compatibilidad: altura máxima sobre la línea fuente-receptor."""
    max_clearance = 0.0
    for t, terrain in zip(fractions, terrain_elevations_m):
        tt = min(max(float(t), 0.0), 1.0)
        line_elev = float(source_elevation_m) + tt * (
            float(target_elevation_m) - float(source_elevation_m)
        )
        max_clearance = max(max_clearance, float(terrain) - line_elev)
    return max(0.0, max_clearance)


def pair_features(
    site_lat: float,
    site_lon: float,
    zone_lat: float,
    zone_lon: float,
    *,
    site_elevation_m: float | None = None,
    zone_elevation_m: float | None = None,
) -> dict[str, float | None]:
    distance = haversine_km(site_lat, site_lon, zone_lat, zone_lon)
    delta = None
    if site_elevation_m is not None and zone_elevation_m is not None:
        delta = float(zone_elevation_m) - float(site_elevation_m)
    return {
        "distance_km": distance,
        "azimuth_deg": bearing_deg(site_lat, site_lon, zone_lat, zone_lon),
        "elevation_diff_m": delta,
        "elevation_angle_deg": elevation_angle_deg(
            distance,
            zone_elevation_m,
            site_elevation_m,
        ),
    }
