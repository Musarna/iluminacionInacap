from __future__ import annotations

from src.config import get_settings
from src.datos.repositorios import CSVRepository, PostgresRepository


def build_repository():
    settings = get_settings()
    if settings.database_enabled:
        try:
            return PostgresRepository(settings.database_url), "PostgreSQL/PostGIS"
        except Exception:
            # Si falla la construcción de la conexión, la app aún puede abrirse.
            pass
    return CSVRepository(), "CSV de contingencia"
