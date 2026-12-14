from __future__ import annotations

import pandas as pd

from src.datos.repositorios import AnalysisRepository, Site


class ServicioAnalisis:
    def __init__(self, repo: AnalysisRepository) -> None:
        self.repo = repo

    def sitios_disponibles(self) -> list[Site]:
        return self.repo.sites()

    def validar_datos_minimos(self, site_id: str) -> tuple[pd.DataFrame, list[str]]:
        df = self.repo.load_analysis_data(site_id)
        warnings: list[str] = []
        required = {"zone_id", "radiance", "distance_km", "latitude", "longitude"}
        missing = required.difference(df.columns)
        if missing:
            raise ValueError(f"Faltan datos mínimos: {sorted(missing)}")
        if df.empty:
            raise ValueError("No hay zonas disponibles para el sitio seleccionado.")

        has_dem = "zone_elevation_m" in df.columns and not df["zone_elevation_m"].isna().all()
        has_profile = (
            ("terrain_barrier_m" in df.columns and not df["terrain_barrier_m"].isna().all())
            or ("terrain_screening_angle_deg" in df.columns and not df["terrain_screening_angle_deg"].isna().all())
        )

        if not has_dem:
            warnings.append(
                "Este conjunto de datos no incluye NASADEM. El ranking principal sigue disponible con radiancia y distancia."
            )
        elif not has_profile:
            warnings.append(
                "El dataset incluye elevación/relieve NASADEM, pero no perfiles fuente–receptor. "
                "Regenera el ETL regional para activar el screening geométrico."
            )
        return df, warnings
