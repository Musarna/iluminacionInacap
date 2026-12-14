"""Carga el dataset regional en PostgreSQL/PostGIS y genera features zona-sitio.

Uso (PowerShell):
  $env:DATABASE_URL="postgresql://..."
  python scripts/load_to_postgis.py --init-schema --csv data/viirs_coquimbo.csv
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd
from pyproj import Transformer
from shapely.geometry import box
from shapely.ops import transform as shp_transform
from sqlalchemy import create_engine, text

from src.config import DEFAULT_CELL_KM, DEFAULT_SITE_ID
from src.data import load_zones
from src.datos.repositorios import catalog_sites
from src.features.spatial import pair_features


def polygon_wkt(lat: float, lon: float, cell_km: float) -> str:
    to_utm = Transformer.from_crs("EPSG:4326", "EPSG:32719", always_xy=True).transform
    to_wgs = Transformer.from_crs("EPSG:32719", "EPSG:4326", always_xy=True).transform
    x, y = to_utm(lon, lat)
    h = cell_km * 1000.0 / 2.0
    return shp_transform(to_wgs, box(x - h, y - h, x + h, y + h)).wkt


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--csv", default="data/viirs_coquimbo.csv")
    p.add_argument("--cell-km", type=float, default=DEFAULT_CELL_KM)
    p.add_argument("--database-url", default=os.getenv("DATABASE_URL"))
    p.add_argument("--init-schema", action="store_true", help="Crea extensión/tablas desde sql/schema.sql antes de cargar")
    args = p.parse_args()
    if not args.database_url:
        raise SystemExit("Falta DATABASE_URL o --database-url")

    df = load_zones(args.csv)
    database_url = args.database_url
    if database_url.startswith("postgresql://"):
        database_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    from sqlalchemy.pool import NullPool
    engine = create_engine(database_url, poolclass=NullPool, connect_args={"sslmode": "require"})

    if args.init_schema:
        schema_path = PROJECT_ROOT / "sql" / "schema.sql"
        statements = [x.strip() for x in schema_path.read_text(encoding="utf-8").split(";") if x.strip()]
        with engine.begin() as conn:
            for statement in statements:
                conn.exec_driver_sql(statement)
        print(f"Esquema inicializado desde {schema_path}")

    upsert_site = text("""
        INSERT INTO sites(site_id, name, latitude, longitude, elevation_m, geom)
        VALUES (:site_id, :name, :latitude, :longitude, :elevation_m,
                ST_SetSRID(ST_MakePoint(:longitude, :latitude), 4326))
        ON CONFLICT(site_id) DO UPDATE SET
          name=EXCLUDED.name, latitude=EXCLUDED.latitude, longitude=EXCLUDED.longitude,
          elevation_m=EXCLUDED.elevation_m, geom=EXCLUDED.geom
    """)
    upsert_zone = text("""
        INSERT INTO zones(zone_id, admin_region, cell_km, centroid, geom)
        VALUES (
          :zone_id, :admin_region, :cell_km,
          ST_SetSRID(ST_MakePoint(:longitude, :latitude), 4326),
          ST_GeomFromText(:geom_wkt, 4326)
        )
        ON CONFLICT(zone_id) DO UPDATE SET
          admin_region=EXCLUDED.admin_region,
          cell_km=EXCLUDED.cell_km,
          centroid=EXCLUDED.centroid,
          geom=EXCLUDED.geom
    """)
    upsert_obs = text("""
        INSERT INTO viirs_observations(
          zone_id, period_start, period_end, radiance, cf_cvg, data_source
        ) VALUES (
          :zone_id, CAST(:period_start AS date), CAST(:period_end AS date),
          :radiance, :cf_cvg, :data_source
        )
        ON CONFLICT(zone_id, period_start, period_end, data_source) DO UPDATE SET
          radiance=EXCLUDED.radiance, cf_cvg=EXCLUDED.cf_cvg
    """)
    upsert_feature = text("""
        INSERT INTO spatial_features(
          zone_id, site_id, distance_km, azimuth_deg, zone_elevation_m,
          site_elevation_m, elevation_diff_m, elevation_angle_deg, relief_m,
          terrain_barrier_m, terrain_screening_angle_deg, topography_source, dem_source, feature_version
        ) VALUES (
          :zone_id, :site_id, :distance_km, :azimuth_deg, :zone_elevation_m,
          :site_elevation_m, :elevation_diff_m, :elevation_angle_deg, :relief_m,
          :terrain_barrier_m, :terrain_screening_angle_deg, :topography_source, :dem_source, 'spatial-v3'
        )
        ON CONFLICT(zone_id, site_id, feature_version) DO UPDATE SET
          distance_km=EXCLUDED.distance_km,
          azimuth_deg=EXCLUDED.azimuth_deg,
          zone_elevation_m=EXCLUDED.zone_elevation_m,
          site_elevation_m=EXCLUDED.site_elevation_m,
          elevation_diff_m=EXCLUDED.elevation_diff_m,
          elevation_angle_deg=EXCLUDED.elevation_angle_deg,
          relief_m=EXCLUDED.relief_m,
          terrain_barrier_m=EXCLUDED.terrain_barrier_m,
          terrain_screening_angle_deg=EXCLUDED.terrain_screening_angle_deg,
          topography_source=EXCLUDED.topography_source,
          dem_source=EXCLUDED.dem_source
    """)

    def maybe(row, name):
        value = row.get(name)
        return None if pd.isna(value) else value

    sites = catalog_sites()
    # El CSV antiguo puede seguir cargándose para contingencia, pero su cobertura
    # solo es defendible para Tololo.
    is_regional = Path(args.csv).name == "viirs_coquimbo.csv"
    if not is_regional:
        sites = [s for s in sites if s.site_id == DEFAULT_SITE_ID]
        print("AVISO: dataset legacy centrado en Tololo; solo se generarán features para Tololo.")

    with engine.begin() as conn:
        for site in catalog_sites():
            conn.execute(upsert_site, {
                "site_id": site.site_id,
                "name": site.name,
                "latitude": site.latitude,
                "longitude": site.longitude,
                "elevation_m": site.elevation_m,
            })

        for _, row in df.iterrows():
            lat, lon = float(row.latitude), float(row.longitude)
            geom_wkt = str(row.get("geometry_wkt")) if pd.notna(row.get("geometry_wkt")) else polygon_wkt(lat, lon, args.cell_km)
            conn.execute(upsert_zone, {
                "zone_id": str(row.zone_id),
                "admin_region": maybe(row, "admin_region") or "Coquimbo",
                "cell_km": float(maybe(row, "cell_km") or args.cell_km),
                "longitude": lon,
                "latitude": lat,
                "geom_wkt": geom_wkt,
            })
            conn.execute(upsert_obs, {
                "zone_id": str(row.zone_id),
                "period_start": maybe(row, "period_start"),
                "period_end": maybe(row, "period_end"),
                "radiance": float(row.radiance),
                "cf_cvg": maybe(row, "cf_cvg"),
                "data_source": str(row.data_source),
            })

            zone_elev = maybe(row, "zone_elevation_m")
            for site in sites:
                pair = pair_features(
                    site.latitude,
                    site.longitude,
                    lat,
                    lon,
                    site_elevation_m=site.elevation_m,
                    zone_elevation_m=zone_elev,
                )
                conn.execute(upsert_feature, {
                    "zone_id": str(row.zone_id),
                    "site_id": site.site_id,
                    "distance_km": pair["distance_km"],
                    "azimuth_deg": pair["azimuth_deg"],
                    "zone_elevation_m": zone_elev,
                    "site_elevation_m": site.elevation_m,
                    "elevation_diff_m": pair["elevation_diff_m"],
                    "elevation_angle_deg": pair["elevation_angle_deg"],
                    "relief_m": maybe(row, "relief_m"),
                    "terrain_barrier_m": maybe(row, f"terrain_barrier_{site.site_id}_m"),
                    "terrain_screening_angle_deg": maybe(row, f"terrain_screening_angle_{site.site_id}_deg"),
                    "topography_source": (
                        "NASADEM perfil fuente-receptor"
                        if (
                            maybe(row, f"terrain_barrier_{site.site_id}_m") is not None
                            or maybe(row, f"terrain_screening_angle_{site.site_id}_deg") is not None
                        )
                        else None
                    ),
                    "dem_source": maybe(row, "dem_source"),
                })
    print(f"Carga completada: {len(df)} zonas desde {args.csv}; {len(sites)} sitio(s) con features.")


if __name__ == "__main__":
    main()
