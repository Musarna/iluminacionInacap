"""Compatibilidad con el MVP anterior.

La lógica analítica vive en src.modelos.baseline, de acuerdo con la separación
de responsabilidades definida en la arquitectura.
"""
from src.modelos.baseline import (  # noqa: F401
    REQUIRED_COLUMNS,
    contribution_index,
    duriscoe_alpha,
    effective_distance_km,
    rank_zones,
    screening_diagnostics,
    validate_input,
)
