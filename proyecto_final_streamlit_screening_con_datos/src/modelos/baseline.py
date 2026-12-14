from __future__ import annotations

import numpy as np
import pandas as pd

from src.config import DEFAULT_ALPHA, DEFAULT_SPATIAL_SCALE_KM, MODEL_VERSION

REQUIRED_COLUMNS = {"zone_id", "latitude", "longitude", "radiance", "distance_km"}

DURISCOE_ALPHA_SCALE = 2.3
DURISCOE_DISTANCE_SCALE_KM = 350.0
DURISCOE_ALPHA_POWER = 0.28
_NUMERIC_DISTANCE_EPS_KM = 1e-6
_NUMERIC_SCREENING_EPS = 1e-9


def validate_input(df: pd.DataFrame) -> None:
    missing = REQUIRED_COLUMNS.difference(df.columns)
    if missing:
        raise ValueError(f"Faltan columnas obligatorias: {sorted(missing)}")
    if df.empty:
        raise ValueError("El conjunto de zonas está vacío.")
    if df["zone_id"].duplicated().any():
        raise ValueError("zone_id debe ser único.")

    distance = pd.to_numeric(df["distance_km"], errors="coerce")
    if distance.isna().all():
        raise ValueError("No hay distancias válidas.")
    if (distance.dropna() < 0).any():
        raise ValueError("distance_km no puede ser negativa.")


def effective_distance_km(
    distance_km: pd.Series | np.ndarray,
    *,
    spatial_scale_km: float = DEFAULT_SPATIAL_SCALE_KM,
) -> np.ndarray:
    """Compatibilidad histórica: el modelo final usa la distancia real."""
    _ = spatial_scale_km
    return np.maximum(np.asarray(distance_km, dtype=float), _NUMERIC_DISTANCE_EPS_KM)


def duriscoe_alpha(distance_km: pd.Series | np.ndarray | float) -> np.ndarray:
    """Exponente de distancia variable del modelo Duriscoe.

    alpha(d) = 2.3 * (d / 350)^0.28, con d en kilómetros.
    """
    d = np.maximum(np.asarray(distance_km, dtype=float), _NUMERIC_DISTANCE_EPS_KM)
    return DURISCOE_ALPHA_SCALE * np.power(
        d / DURISCOE_DISTANCE_SCALE_KM,
        DURISCOE_ALPHA_POWER,
    )


def screening_diagnostics(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Normaliza las métricas de screening geométrico procedentes del perfil DEM.

    Retorna (barrier_m, screening_angle_deg, profile_available, blocked).
    No transforma estas métricas en porcentajes de atenuación radiativa.
    """
    n = len(df)
    barrier = pd.to_numeric(
        df.get("terrain_barrier_m", pd.Series(np.nan, index=df.index)),
        errors="coerce",
    ).to_numpy(dtype=float)
    angle = pd.to_numeric(
        df.get("terrain_screening_angle_deg", pd.Series(np.nan, index=df.index)),
        errors="coerce",
    ).to_numpy(dtype=float)

    available = np.isfinite(barrier) | np.isfinite(angle)
    barrier_clean = np.where(np.isfinite(barrier), np.maximum(barrier, 0.0), np.nan)
    angle_clean = np.where(np.isfinite(angle), np.maximum(angle, 0.0), np.nan)

    blocked = available & (
        (np.nan_to_num(barrier_clean, nan=0.0) > _NUMERIC_SCREENING_EPS)
        | (np.nan_to_num(angle_clean, nan=0.0) > _NUMERIC_SCREENING_EPS)
    )
    return barrier_clean, angle_clean, available, blocked


def contribution_index(
    radiance: pd.Series | np.ndarray,
    distance_km: pd.Series | np.ndarray,
    *,
    alpha: float | None = None,
    spatial_scale_km: float | None = None,
    **_ignored,
) -> np.ndarray:
    """Índice relativo principal de contribución.

    C_i ∝ L_i * d_i^(-alpha(d_i))
    alpha(d) = 2.3 * (d / 350)^0.28

    El ranking principal no aplica una atenuación porcentual topográfica no
    calibrada. El screening NASADEM se conserva como diagnóstico geométrico y
    como escenario estricto de sensibilidad por separado.
    """
    _ = alpha
    _ = spatial_scale_km

    r = np.maximum(np.asarray(radiance, dtype=float), 0.0)
    d = np.maximum(np.asarray(distance_km, dtype=float), _NUMERIC_DISTANCE_EPS_KM)
    exponent = duriscoe_alpha(d)
    return r / np.power(d, exponent)


def rank_zones(
    df: pd.DataFrame,
    *,
    reduction_pct: float = 20.0,
    alpha: float = DEFAULT_ALPHA,
    spatial_scale_km: float = DEFAULT_SPATIAL_SCALE_KM,
) -> pd.DataFrame:
    """Simula una reducción uniforme y genera el ranking territorial.

    El ranking principal utiliza radiancia + propagación Duriscoe. Si el ETL
    dispone de perfiles NASADEM, se añade un diagnóstico de screening y un
    escenario geométrico estricto de sensibilidad donde las trayectorias con
    barrera detectada se consideran ocultas. Ese escenario NO es una predicción
    física completa del skyglow ni reemplaza el ranking principal.
    """
    validate_input(df)
    if not 0 < reduction_pct < 100:
        raise ValueError("reduction_pct debe estar entre 0 y 100.")

    out = df.copy()
    out["radiance"] = pd.to_numeric(out["radiance"], errors="coerce").fillna(0.0)
    out["distance_km"] = pd.to_numeric(out["distance_km"], errors="coerce")
    out = out.dropna(subset=["distance_km"]).copy()

    out["effective_distance_km"] = effective_distance_km(
        out["distance_km"], spatial_scale_km=spatial_scale_km
    )
    out["distance_exponent"] = duriscoe_alpha(out["distance_km"].to_numpy(dtype=float))

    barrier_m, screening_angle, profile_available, blocked = screening_diagnostics(out)
    out["terrain_barrier_m"] = barrier_m
    out["terrain_screening_angle_deg"] = screening_angle
    out["screening_profile_available"] = profile_available
    out["screening_detected"] = blocked
    out["screening_status"] = np.where(
        ~profile_available,
        "No evaluado",
        np.where(blocked, "Barrera detectada", "Sin barrera"),
    )
    out["topography_method"] = np.where(profile_available, "perfil_nasadem", "sin_perfil")

    radiance = np.maximum(out["radiance"].to_numpy(dtype=float), 0.0)
    distance = out["distance_km"].to_numpy(dtype=float)

    base = contribution_index(radiance, distance)
    reduction_factor = 1.0 - reduction_pct / 100.0
    reduced = contribution_index(radiance * reduction_factor, distance)

    out["contribution_base"] = base
    out["contribution_reduced"] = reduced
    out["marginal_benefit"] = base - reduced

    # Sensibilidad geométrica estricta: se anula únicamente la contribución de
    # trayectorias con barrera DEM sobre la línea de visión. No se usa como
    # ranking principal porque no modela dispersión atmosférica sobre el relieve.
    visible_strict = (~blocked).astype(float)
    strict_base = base * visible_strict
    strict_reduced = reduced * visible_strict
    out["contribution_strict_screening"] = strict_base
    out["marginal_benefit_strict_screening"] = strict_base - strict_reduced

    out["brightness_rank"] = out["radiance"].rank(method="min", ascending=False).astype(int)
    out["priority_rank"] = out["marginal_benefit"].rank(method="min", ascending=False).astype(int)
    out["priority_rank_strict_screening"] = (
        out["marginal_benefit_strict_screening"].rank(method="min", ascending=False).astype(int)
    )

    out["rank_delta"] = out["brightness_rank"] - out["priority_rank"]
    # Positivo = mejora de posición en el escenario estricto; negativo = cae.
    out["strict_screening_rank_delta"] = (
        out["priority_rank"] - out["priority_rank_strict_screening"]
    )

    max_b = float(out["marginal_benefit"].max()) if len(out) else 0.0
    out["relative_benefit"] = 0.0 if max_b <= 0 else 100.0 * out["marginal_benefit"] / max_b

    n = len(out)
    out["priority_score"] = 100.0 if n <= 1 else 100.0 * (n - out["priority_rank"]) / (n - 1)

    out["model_version"] = MODEL_VERSION
    out["distance_model"] = "duriscoe-2018-variable"
    out["alpha"] = out["distance_exponent"]
    out["spatial_scale_km"] = 0.0
    out["reduction_pct"] = float(reduction_pct)

    return out.sort_values(["priority_rank", "zone_id"]).reset_index(drop=True)
