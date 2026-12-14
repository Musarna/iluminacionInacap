from __future__ import annotations

from datetime import date

import pandas as pd

from src.datos.repositorios import AnalysisRepository


class ServicioTrazabilidad:
    def __init__(self, repo: AnalysisRepository) -> None:
        self.repo = repo

    def registrar(
        self,
        *,
        site_id: str,
        reduction_pct: float,
        model_version: str,
        alpha: float,
        spatial_scale_km: float,
        source_label: str,
        df_source: pd.DataFrame,
        results: pd.DataFrame,
    ) -> str | None:
        def first_date(col: str):
            if col not in df_source.columns or df_source[col].dropna().empty:
                return None
            value = df_source[col].dropna().iloc[0]
            if isinstance(value, date):
                return value
            return str(value)

        metadata = {
            "site_id": site_id,
            "reduction_pct": float(reduction_pct),
            "model_version": model_version,
            "alpha": float(alpha),
            "spatial_scale_km": float(spatial_scale_km),
            "period_start": first_date("period_start"),
            "period_end": first_date("period_end"),
            "source_label": source_label,
        }
        return self.repo.register_execution(metadata, results)
