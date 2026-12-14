from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import pandas as pd

from src.config import DEFAULT_CELL_KM, DEFAULT_SITE_ID, SITE_CATALOG
from src.data import default_data_path, load_zones
from src.features.spatial import pair_features


@dataclass(frozen=True)
class Site:
    site_id: str
    name: str
    latitude: float
    longitude: float
    elevation_m: float | None = None


def catalog_sites() -> list[Site]:
    return [Site(**dict(s)) for s in SITE_CATALOG]


class AnalysisRepository(Protocol):
    def sites(self) -> list[Site]: ...
    def load_analysis_data(self, site_id: str) -> pd.DataFrame: ...
    def register_execution(self, metadata: dict, results: pd.DataFrame) -> str | None: ...


class CSVRepository:
    """Fallback reproducible basado en CSV.

    `viirs_coquimbo.csv` es el formato final y sirve para todos los sitios.
    `viirs_tololo.csv` se conserva únicamente como dataset legacy de la demo.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else default_data_path()
        self.is_regional = self.path.name == "viirs_coquimbo.csv"

    def sites(self) -> list[Site]:
        if self.is_regional:
            return catalog_sites()
        # El CSV antiguo fue recortado alrededor de Tololo: no se ofrecen otros
        # sitios para evitar rankings construidos con cobertura incompleta.
        return [s for s in catalog_sites() if s.site_id == DEFAULT_SITE_ID]

    def load_analysis_data(self, site_id: str) -> pd.DataFrame:
        available = {s.site_id: s for s in self.sites()}
        if site_id not in available:
            raise ValueError(
                f"El CSV actual no tiene cobertura regional para {site_id}. "
                "Ejecute el ETL regional para generar data/viirs_coquimbo.csv."
            )
        site = available[site_id]
        df = load_zones(self.path).copy()
        if "cell_km" not in df.columns:
            # El dataset legacy de la demo usa 10 km; el regional final usa 5 km.
            df["cell_km"] = DEFAULT_CELL_KM if self.is_regional else 10.0

        pairs = [
            pair_features(
                site.latitude,
                site.longitude,
                float(lat),
                float(lon),
                site_elevation_m=site.elevation_m,
                zone_elevation_m=None if "zone_elevation_m" not in df.columns or pd.isna(ze) else float(ze),
            )
            for lat, lon, ze in zip(
                df["latitude"],
                df["longitude"],
                df["zone_elevation_m"] if "zone_elevation_m" in df.columns else [None] * len(df),
            )
        ]
        df["distance_km"] = [p["distance_km"] for p in pairs]
        df["azimuth_deg"] = [p["azimuth_deg"] for p in pairs]
        df["site_elevation_m"] = site.elevation_m
        df["elevation_diff_m"] = [p["elevation_diff_m"] for p in pairs]
        df["elevation_angle_deg"] = [p["elevation_angle_deg"] for p in pairs]

        # El ETL regional puede precalcular un perfil NASADEM por sitio. El
        # CSV sigue siendo territorial, pero expone una columna específica por
        # receptor para evitar consultas remotas durante la interacción.
        barrier_col = f"terrain_barrier_{site.site_id}_m"
        angle_col = f"terrain_screening_angle_{site.site_id}_deg"
        if barrier_col in df.columns:
            df["terrain_barrier_m"] = pd.to_numeric(df[barrier_col], errors="coerce")
        if angle_col in df.columns:
            df["terrain_screening_angle_deg"] = pd.to_numeric(df[angle_col], errors="coerce")
        if barrier_col in df.columns or angle_col in df.columns:
            df["topography_source"] = "NASADEM perfil fuente-receptor"

        # Identifica la celda que contiene al receptor cuando el CSV incluye WKT.
        df["contains_site"] = False
        if "geometry_wkt" in df.columns:
            try:
                from shapely import wkt
                from shapely.geometry import Point
                pt = Point(site.longitude, site.latitude)
                df["contains_site"] = [
                    False if pd.isna(g) else bool(wkt.loads(str(g)).covers(pt))
                    for g in df["geometry_wkt"]
                ]
            except Exception:
                pass
        return df

    def register_execution(self, metadata: dict, results: pd.DataFrame) -> str | None:
        return None


class PostgresRepository:
    """Repositorio PostgreSQL/PostGIS usando una única conexión de aplicación."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine
        from sqlalchemy.pool import NullPool

        if database_url.startswith("postgresql://"):
            database_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)
        self.engine = create_engine(
            database_url,
            poolclass=NullPool,
            connect_args={"sslmode": "require"},
        )

    def sites(self) -> list[Site]:
        from sqlalchemy import text

        sql = text(
            """
            SELECT DISTINCT s.site_id, s.name, s.latitude, s.longitude, s.elevation_m
            FROM sites s
            JOIN spatial_features f ON f.site_id = s.site_id
            ORDER BY CASE WHEN s.site_id='tololo' THEN 0 ELSE 1 END, s.name
            """
        )
        with self.engine.connect() as conn:
            rows = conn.execute(sql).mappings().all()
        return [Site(**dict(r)) for r in rows]

    def load_analysis_data(self, site_id: str) -> pd.DataFrame:
        from sqlalchemy import text

        # La consulta tolera una base creada por una versión anterior: las
        # columnas topográficas nuevas se agregan solo si existen. Además toma
        # la feature_version más reciente por zona-sitio para evitar duplicados
        # al convivir spatial-v1 y spatial-v2.
        with self.engine.connect() as conn:
            feature_columns = set(conn.execute(text(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_name = 'spatial_features'
                """
            )).scalars().all())

        optional_select = []
        for col in ("elevation_angle_deg", "terrain_barrier_m", "terrain_screening_angle_deg", "topography_source"):
            if col in feature_columns:
                optional_select.append(f"f.{col}")
        optional_sql = "" if not optional_select else ",\n                " + ",\n                ".join(optional_select)

        sql = text(f"""
            WITH latest_period AS (
                SELECT MAX(period_end) AS period_end
                FROM viirs_observations
            )
            SELECT
                z.zone_id,
                ST_Y(z.centroid) AS latitude,
                ST_X(z.centroid) AS longitude,
                o.radiance,
                o.cf_cvg,
                f.distance_km,
                f.azimuth_deg,
                f.zone_elevation_m,
                f.site_elevation_m,
                f.elevation_diff_m,
                f.relief_m{optional_sql},
                o.data_source,
                o.period_start,
                o.period_end,
                z.admin_region,
                z.cell_km,
                ST_Covers(z.geom, s.geom) AS contains_site
            FROM zones z
            JOIN viirs_observations o ON o.zone_id = z.zone_id
            JOIN LATERAL (
                SELECT sf.*
                FROM spatial_features sf
                WHERE sf.zone_id = z.zone_id AND sf.site_id = :site_id
                ORDER BY sf.feature_version DESC
                LIMIT 1
            ) f ON TRUE
            JOIN sites s ON s.site_id = f.site_id
            JOIN latest_period lp ON o.period_end = lp.period_end
            ORDER BY z.zone_id
            """)
        with self.engine.connect() as conn:
            out = pd.read_sql(sql, conn, params={"site_id": site_id})

        # Bases antiguas no guardaban el ángulo; se reconstruye localmente sin
        # alterar el esquema ni exigir una recarga inmediata.
        if "elevation_angle_deg" not in out.columns:
            # Se usa la distancia ya almacenada y las elevaciones de ambos extremos.
            from src.features.spatial import elevation_angle_deg
            out["elevation_angle_deg"] = [
                elevation_angle_deg(
                    float(d),
                    None if pd.isna(ze) else float(ze),
                    None if pd.isna(se) else float(se),
                )
                for d, ze, se in zip(out["distance_km"], out["zone_elevation_m"], out["site_elevation_m"])
            ]
        return out

    def register_execution(self, metadata: dict, results: pd.DataFrame) -> str | None:
        from sqlalchemy import text

        insert_execution = text(
            """
            INSERT INTO executions (
                site_id, reduction_pct, model_version, alpha, spatial_scale_km,
                period_start, period_end, source_label, status
            ) VALUES (
                :site_id, :reduction_pct, :model_version, :alpha, :spatial_scale_km,
                CAST(:period_start AS date), CAST(:period_end AS date), :source_label, 'ok'
            )
            RETURNING execution_id::text
            """
        )
        insert_result = text(
            """
            INSERT INTO prioritization_results (
                execution_id, zone_id, priority_rank, brightness_rank, rank_delta,
                marginal_benefit, relative_benefit, priority_score
            ) VALUES (
                CAST(:execution_id AS uuid), :zone_id, :priority_rank, :brightness_rank,
                :rank_delta, :marginal_benefit, :relative_benefit, :priority_score
            )
            """
        )
        with self.engine.begin() as conn:
            execution_id = conn.execute(insert_execution, metadata).scalar_one()
            payload = []
            for row in results.to_dict("records"):
                payload.append({
                    "execution_id": execution_id,
                    "zone_id": str(row["zone_id"]),
                    "priority_rank": int(row["priority_rank"]),
                    "brightness_rank": int(row["brightness_rank"]),
                    "rank_delta": int(row["rank_delta"]),
                    "marginal_benefit": float(row["marginal_benefit"]),
                    "relative_benefit": float(row["relative_benefit"]),
                    "priority_score": float(row["priority_score"]),
                })
            conn.execute(insert_result, payload)
        return execution_id
