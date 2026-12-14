from __future__ import annotations

import pandas as pd

from src.config import DEFAULT_ALPHA, DEFAULT_SPATIAL_SCALE_KM
from src.modelos.baseline import rank_zones


class ServicioEscenarios:
    def simular(
        self,
        df: pd.DataFrame,
        *,
        reduction_pct: float,
        alpha: float = DEFAULT_ALPHA,
        spatial_scale_km: float = DEFAULT_SPATIAL_SCALE_KM,
    ) -> pd.DataFrame:
        """Ejecuta el escenario comparativo sobre datos ya preparados.

        ``alpha`` y ``spatial_scale_km`` se conservan en la firma para mantener
        compatibilidad con versiones previas y trazabilidad histórica. El modelo
        final usa alpha(d) variable y distancia real.
        """
        return rank_zones(
            df,
            reduction_pct=reduction_pct,
            alpha=alpha,
            spatial_scale_km=spatial_scale_km,
        )
