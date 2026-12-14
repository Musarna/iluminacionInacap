"""Verificación mínima de la base usada por la app."""
from __future__ import annotations

import os
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.datos.repositorios import PostgresRepository


def main() -> None:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise SystemExit("Falta DATABASE_URL")
    repo = PostgresRepository(url)
    sites = repo.sites()
    if not sites:
        raise SystemExit("No hay sitios con features disponibles")

    required = {"zone_id", "radiance", "distance_km", "period_start", "period_end", "contains_site"}
    summaries = []
    for site in sites:
        df = repo.load_analysis_data(site.site_id)
        if df.empty:
            raise SystemExit(f"La consulta analítica no devolvió zonas para {site.name}")
        missing = sorted(required - set(df.columns))
        if missing:
            raise SystemExit(f"Faltan columnas para {site.name}: {missing}")
        summaries.append(f"{site.name}: {len(df)} zonas")

    print("OK · " + " · ".join(summaries))


if __name__ == "__main__":
    main()
