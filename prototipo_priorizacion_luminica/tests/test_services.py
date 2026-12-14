import pandas as pd

from src.config import MODEL_VERSION
from src.datos.repositorios import Site
from src.servicios.analisis import ServicioAnalisis
from src.servicios.escenarios import ServicioEscenarios
from src.servicios.exportacion import ServicioExportacion
from src.servicios.trazabilidad import ServicioTrazabilidad


def sample():
    return pd.DataFrame({
        "zone_id": ["A", "B", "C"],
        "latitude": [-30.0, -30.1, -30.2],
        "longitude": [-70.8, -70.9, -71.0],
        "radiance": [10.0, 20.0, 100.0],
        "distance_km": [5.0, 20.0, 100.0],
    })


def test_export_has_site_metadata():
    ranked = ServicioEscenarios().simular(sample(), reduction_pct=20)
    raw = ServicioExportacion.ranking_csv(ranked, site_id="tololo").decode("utf-8")
    assert raw.startswith("site_id,")
    assert "tololo" in raw


class FakeRepo:
    def __init__(self):
        self.saved = None

    def sites(self):
        return [Site("tololo", "Cerro Tololo", -30.17, -70.80)]

    def load_analysis_data(self, site_id):
        df = sample().copy()
        df["data_source"] = "VIIRS:test:2026-06-01:2026-09-01"
        df["period_start"] = "2026-06-01"
        df["period_end"] = "2026-09-01"
        return df

    def register_execution(self, metadata, results):
        self.saved = (metadata, results.copy())
        return "fake-execution-id"


def test_analysis_service_validates_minimum_and_warns_missing_dem():
    df, warnings = ServicioAnalisis(FakeRepo()).validar_datos_minimos("tololo")
    assert len(df) == 3
    assert warnings


def test_traceability_passes_metadata_to_repository():
    repo = FakeRepo()
    source = repo.load_analysis_data("tololo")
    ranked = ServicioEscenarios().simular(source, reduction_pct=20)
    execution_id = ServicioTrazabilidad(repo).registrar(
        site_id="tololo",
        reduction_pct=20,
        model_version=MODEL_VERSION,
        alpha=0.0,
        spatial_scale_km=0.0,
        source_label="test",
        df_source=source,
        results=ranked,
    )
    assert execution_id == "fake-execution-id"
    assert repo.saved[0]["period_start"] == "2026-06-01"


def test_regional_csv_exposes_sites_and_site_specific_screening(tmp_path):
    from src.datos.repositorios import CSVRepository

    path = tmp_path / "viirs_coquimbo.csv"
    pd.DataFrame({
        "zone_id": ["G0001", "G0002"],
        "latitude": [-30.2, -29.3],
        "longitude": [-70.8, -70.7],
        "radiance": [3.0, 4.0],
        "zone_elevation_m": [1000.0, 1200.0],
        "relief_m": [500.0, 800.0],
        "data_source": ["VIIRS:test:2026-06-01:2026-09-01"] * 2,
        "period_start": ["2026-06-01"] * 2,
        "period_end": ["2026-09-01"] * 2,
        "terrain_barrier_tololo_m": [0.0, 250.0],
        "terrain_screening_angle_tololo_deg": [0.0, 1.5],
        "terrain_barrier_la_silla_m": [100.0, 0.0],
        "terrain_screening_angle_la_silla_deg": [0.6, 0.0],
    }).to_csv(path, index=False)

    repo = CSVRepository(path)
    ids = {s.site_id for s in repo.sites()}
    assert {"tololo", "gemini_south", "la_silla", "mamalluca", "collowara", "cruz_del_sur"}.issubset(ids)

    tololo = repo.load_analysis_data("tololo")
    la_silla = repo.load_analysis_data("la_silla")
    assert not tololo["distance_km"].equals(la_silla["distance_km"])
    assert set(la_silla["site_elevation_m"]) == {2400.0}
    assert list(tololo["terrain_barrier_m"]) == [0.0, 250.0]
    assert list(tololo["terrain_screening_angle_deg"]) == [0.0, 1.5]
    assert list(la_silla["terrain_screening_angle_deg"]) == [0.6, 0.0]


def test_pair_features_include_elevation_angle():
    from src.features.spatial import pair_features
    p = pair_features(
        -30.17, -70.80, -30.20, -70.80,
        site_elevation_m=2200.0, zone_elevation_m=1200.0,
    )
    assert p["elevation_diff_m"] == -1000.0
    assert p["elevation_angle_deg"] is not None
    assert p["elevation_angle_deg"] > 0


def test_terrain_screening_profile_geometry():
    from src.features.spatial import terrain_screening_from_profile
    barrier, angle = terrain_screening_from_profile(
        [0.25, 0.5, 0.75],
        [1100.0, 1700.0, 1500.0],
        source_elevation_m=1000.0,
        target_elevation_m=2000.0,
        total_distance_km=10.0,
    )
    assert abs(barrier - 200.0) < 1e-9
    assert angle > 0.0
