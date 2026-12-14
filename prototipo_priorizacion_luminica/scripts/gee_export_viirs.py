"""ETL regional de Coquimbo.

Extrae VIIRS y NASADEM desde Google Earth Engine, agrega ambos a una grilla
territorial común para toda la Región de Coquimbo y genera
`data/viirs_coquimbo.csv`.

La salida es independiente del sitio receptor: distancia, azimut y diferencia
de altura se calculan después para cada par zona-sitio.

Uso:
  python scripts/gee_export_viirs.py --project iluminacioninacap --authenticate
"""
from __future__ import annotations

import argparse
from math import ceil, floor
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd
from pyproj import Transformer
from shapely.geometry import Point, box, shape
from shapely.ops import transform as shp_transform

from src.config import DEFAULT_CELL_KM, SITE_CATALOG, TOLOLO_LAT, TOLOLO_LON
from src.data import haversine_km
from src.features.spatial import terrain_screening_from_profile

VIIRS_DATASET = "NOAA/VIIRS/DNB/MONTHLY_V1/VCMCFG"
DEM_DATASET = "NASA/NASADEM_HGT/001"
ADMIN_DATASET = "FAO/GAUL/2025/level1"


def load_coquimbo_boundary(ee):
    """Obtiene el límite administrativo de Coquimbo.

    Se usa Tololo solo como punto estable para identificar la región en GAUL;
    esto no convierte a Tololo en el receptor del análisis.
    """
    probe = ee.Geometry.Point([TOLOLO_LON, TOLOLO_LAT])
    chile = ee.FeatureCollection(ADMIN_DATASET).filter(ee.Filter.eq("ISO3_CODE", "CHL"))
    if int(chile.size().getInfo()) == 0:
        chile = ee.FeatureCollection(ADMIN_DATASET).filter(ee.Filter.eq("GAUL0_NAME", "Chile"))
    region_fc = chile.filterBounds(probe)
    if int(region_fc.size().getInfo()) == 0:
        available = chile.aggregate_array("GAUL1_NAME").distinct().sort().getInfo()
        raise RuntimeError(f"No se detectó la Región de Coquimbo. Regiones disponibles: {available}")
    region = ee.Feature(region_fc.first())
    print(f"Límite administrativo detectado: {region.get('GAUL1_NAME').getInfo()}, Chile")
    return shape(region.geometry().getInfo())


def build_regional_grid(region_geom, cell_km: float):
    """Crea celdas métricas de `cell_km` cuyo centro cae dentro de Coquimbo."""
    to_utm = Transformer.from_crs("EPSG:4326", "EPSG:32719", always_xy=True).transform
    to_wgs = Transformer.from_crs("EPSG:32719", "EPSG:4326", always_xy=True).transform
    region_utm = shp_transform(to_utm, region_geom)
    minx, miny, maxx, maxy = region_utm.bounds
    cell_m = cell_km * 1000.0
    start_x = floor(minx / cell_m) * cell_m
    start_y = floor(miny / cell_m) * cell_m
    nx = int(ceil((maxx - start_x) / cell_m))
    ny = int(ceil((maxy - start_y) / cell_m))

    rows = []
    zid = 1
    for ix in range(nx):
        for iy in range(ny):
            x0 = start_x + ix * cell_m
            y0 = start_y + iy * cell_m
            poly_utm = box(x0, y0, x0 + cell_m, y0 + cell_m)
            centroid_utm = poly_utm.centroid
            if not region_utm.covers(centroid_utm):
                continue
            poly_wgs = shp_transform(to_wgs, poly_utm)
            centroid_wgs = shp_transform(to_wgs, centroid_utm)
            rows.append({
                "zone_id": f"G{zid:04d}",
                "polygon": [[float(x), float(y)] for x, y in poly_wgs.exterior.coords],
                "geometry_wkt": poly_wgs.wkt,
                "latitude": float(centroid_wgs.y),
                "longitude": float(centroid_wgs.x),
            })
            zid += 1
    return rows



def add_terrain_profiles(
    ee, dem, records, *, profile_step_km: float = 2.5,
    batch_size: int = 120, max_points_per_query: int = 3500,
):
    """Precalcula apantallamiento geométrico NASADEM para los sitios del catálogo.

    Para cada zona-sitio se muestrea el DEM a lo largo de la trayectoria y se
    calcula la máxima altura del terreno por encima de la línea recta que une
    ambos extremos y el ángulo máximo de screening sobre la línea de visión.
    El resultado se guarda por sitio en el
    CSV y la aplicación lo usa sin hacer consultas remotas durante la sesión.

    La interpolación lat/lon es suficiente para trayectos regionales (<~200 km)
    y el paso se limita para evitar un volumen excesivo de features en Earth
    Engine. Esta métrica es geométrica; no es una estimación radiativa directa.
    """
    if not records:
        return records

    dem_named = dem.rename("terrain_elevation_m")
    step = max(float(profile_step_km), 0.5)
    max_points = max(250, min(int(max_points_per_query), 4500))

    for site in SITE_CATALOG:
        site_id = str(site["site_id"])
        site_lat = float(site["latitude"])
        site_lon = float(site["longitude"])
        site_elev = site.get("elevation_m")
        if site_elev is None:
            continue

        barrier_by_zone: dict[str, float | None] = {}
        angle_by_zone: dict[str, float | None] = {}
        for start in range(0, len(records), batch_size):
            batch = records[start:start + batch_size]
            point_features = []
            direct_zero = []

            for row in batch:
                zid = str(row["zone_id"])
                zone_elev = row.get("zone_elevation_m")
                if zone_elev is None:
                    barrier_by_zone[zid] = None
                    angle_by_zone[zid] = None
                    continue

                zlat = float(row["latitude"])
                zlon = float(row["longitude"])
                distance = haversine_km(zlat, zlon, site_lat, site_lon)
                segments = max(2, min(80, int(ceil(distance / step))))
                if segments <= 2 and distance < step:
                    direct_zero.append(zid)
                    continue

                for k in range(1, segments):
                    t = k / segments
                    lat = zlat + t * (site_lat - zlat)
                    lon = zlon + t * (site_lon - zlon)
                    point_features.append(ee.Feature(
                        ee.Geometry.Point([lon, lat]),
                        {"zone_id": zid, "t": float(t)},
                    ))

            for zid in direct_zero:
                barrier_by_zone[zid] = 0.0
                angle_by_zone[zid] = 0.0

            if not point_features:
                continue

            # Earth Engine aborta algunas consultas cuando una colección acumula
            # >5000 elementos. Un lote de zonas puede superar ese límite porque
            # cada trayectoria contiene decenas de puntos. Por eso el límite se
            # aplica a los PUNTOS de muestreo, no solo a las zonas.
            samples: dict[str, list[tuple[float, float]]] = {}
            n_point_chunks = int(ceil(len(point_features) / max_points))
            for point_start in range(0, len(point_features), max_points):
                point_chunk = point_features[point_start:point_start + max_points]
                sampled = dem_named.sampleRegions(
                    collection=ee.FeatureCollection(point_chunk),
                    properties=["zone_id", "t"],
                    scale=30,
                    geometries=False,
                ).getInfo()

                for feat in sampled.get("features", []):
                    prop = feat.get("properties", {})
                    zid = str(prop.get("zone_id"))
                    t = prop.get("t")
                    elev = prop.get("terrain_elevation_m")
                    if t is None or elev is None:
                        continue
                    samples.setdefault(zid, []).append((float(t), float(elev)))

            if n_point_chunks > 1:
                print(
                    f"  {site['name']}: lote {start // batch_size + 1} -> "
                    f"{len(point_features)} puntos en {n_point_chunks} consultas"
                )

            source_by_id = {str(r["zone_id"]): r for r in batch}
            for zid, vals in samples.items():
                vals.sort(key=lambda x: x[0])
                row = source_by_id[zid]
                barrier_m, screening_angle_deg = terrain_screening_from_profile(
                    [v[0] for v in vals],
                    [v[1] for v in vals],
                    source_elevation_m=float(row["zone_elevation_m"]),
                    target_elevation_m=float(site_elev),
                    total_distance_km=haversine_km(
                        float(row["latitude"]), float(row["longitude"]), site_lat, site_lon
                    ),
                )
                barrier_by_zone[zid] = barrier_m
                angle_by_zone[zid] = screening_angle_deg

        barrier_col = f"terrain_barrier_{site_id}_m"
        angle_col = f"terrain_screening_angle_{site_id}_deg"
        for row in records:
            zid = str(row["zone_id"])
            row[barrier_col] = barrier_by_zone.get(zid)
            row[angle_col] = angle_by_zone.get(zid)
        print(
            f"Perfil NASADEM: {site['name']} -> "
            f"{sum(v is not None for v in barrier_by_zone.values())} zonas"
        )

    for row in records:
        row["terrain_profile_step_km"] = step
        row["topography_source"] = f"{DEM_DATASET}:profile"
    return records


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--project", required=True)
    p.add_argument("--start", default="2026-06-01")
    p.add_argument("--end", default="2026-09-01", help="Fecha final exclusiva")
    p.add_argument("--cell-km", type=float, default=DEFAULT_CELL_KM)
    p.add_argument("--min-coverage", type=float, default=1.0)
    p.add_argument("--output", default="data/viirs_coquimbo.csv")
    p.add_argument("--profile-step-km", type=float, default=2.5, help="Paso aproximado del perfil NASADEM fuente-receptor")
    p.add_argument("--profile-max-points", type=int, default=3500, help="Máximo de puntos NASADEM por consulta a Earth Engine (dejar bajo 5000)")
    p.add_argument("--skip-terrain-profiles", action="store_true", help="Omite perfiles de trayectoria y conserva solo elevación/relieve por celda")
    p.add_argument("--authenticate", action="store_true")
    args = p.parse_args()

    import ee
    if args.authenticate:
        ee.Authenticate()
    ee.Initialize(project=args.project)

    region = load_coquimbo_boundary(ee)
    grid = build_regional_grid(region, args.cell_km)
    print(f"Grilla regional: {len(grid)} celdas de {args.cell_km:g}×{args.cell_km:g} km con centro en Coquimbo")
    if not grid:
        raise RuntimeError("La grilla regional quedó vacía.")

    features = []
    row_by_id = {}
    for row in grid:
        row_by_id[row["zone_id"]] = row
        geom = ee.Geometry.Polygon([row["polygon"]], proj="EPSG:4326", geodesic=False)
        features.append(ee.Feature(geom, {
            "zone_id": row["zone_id"],
            "latitude": row["latitude"],
            "longitude": row["longitude"],
        }))
    fc = ee.FeatureCollection(features)

    def prep(img):
        valid = img.select("cf_cvg").gt(0)
        return img.select(["avg_rad", "cf_cvg"], ["radiance", "coverage"]).updateMask(valid)

    collection = ee.ImageCollection(VIIRS_DATASET).filterDate(args.start, args.end).map(prep)
    composite = collection.mean()
    dem = ee.Image(DEM_DATASET).select("elevation")

    def enrich(feature):
        geom = feature.geometry()
        viirs = composite.reduceRegion(
            reducer=ee.Reducer.mean(), geometry=geom, scale=463.83, maxPixels=1e8
        )
        elev_mean = dem.reduceRegion(
            reducer=ee.Reducer.mean(), geometry=geom, scale=30, maxPixels=1e8
        )
        elev_range = dem.reduceRegion(
            reducer=ee.Reducer.minMax(), geometry=geom, scale=30, maxPixels=1e8
        )
        return feature.set({
            "radiance": viirs.get("radiance"),
            "coverage": viirs.get("coverage"),
            "elevation_mean": elev_mean.get("elevation"),
            "elevation_min": elev_range.get("elevation_min"),
            "elevation_max": elev_range.get("elevation_max"),
        })

    info = fc.map(enrich).getInfo()
    records = []
    for feat in info.get("features", []):
        prop = feat.get("properties", {})
        rad = prop.get("radiance")
        cov = prop.get("coverage")
        if rad is None or cov is None or float(cov) < args.min_coverage:
            continue
        elev_mean = prop.get("elevation_mean")
        elev_min = prop.get("elevation_min")
        elev_max = prop.get("elevation_max")
        elev_mean = float(elev_mean) if elev_mean is not None else None
        relief = None
        if elev_min is not None and elev_max is not None:
            relief = float(elev_max) - float(elev_min)
        zid = prop["zone_id"]
        records.append({
            "zone_id": zid,
            "latitude": float(prop["latitude"]),
            "longitude": float(prop["longitude"]),
            "geometry_wkt": row_by_id[zid]["geometry_wkt"],
            "radiance": max(float(rad), 0.0),
            "cf_cvg": float(cov),
            "zone_elevation_m": elev_mean,
            "relief_m": relief,
            "dem_source": DEM_DATASET,
            "data_source": f"VIIRS:{VIIRS_DATASET}:{args.start}:{args.end}",
            "period_start": args.start,
            "period_end": args.end,
            "admin_region": "Coquimbo",
            "cell_km": float(args.cell_km),
        })

    if not args.skip_terrain_profiles:
        try:
            records = add_terrain_profiles(
                ee, dem, records, profile_step_km=args.profile_step_km,
                max_points_per_query=args.profile_max_points,
            )
        except Exception as exc:
            print(f"AVISO: no se pudieron calcular perfiles NASADEM ({exc}). Se conserva el proxy topográfico local.")

    out = pd.DataFrame(records).sort_values("zone_id")
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(args.output, index=False)
    print(f"Guardadas {len(out)} zonas regionales en {args.output}")
    print(f"DEM: {DEM_DATASET}")


if __name__ == "__main__":
    main()
