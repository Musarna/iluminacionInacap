import numpy as np
import pandas as pd

from src.config import DEFAULT_SPATIAL_SCALE_KM, MODEL_VERSION
from src.model import contribution_index, duriscoe_alpha, effective_distance_km, rank_zones


def sample():
    return pd.DataFrame({
        "zone_id": ["A", "B", "C"],
        "latitude": [-30.0, -30.1, -30.2],
        "longitude": [-70.8, -70.9, -71.0],
        "radiance": [10.0, 20.0, 100.0],
        "distance_km": [5.0, 20.0, 100.0],
    })


def test_final_model_has_no_distance_floor():
    assert DEFAULT_SPATIAL_SCALE_KM == 0.0
    distances = effective_distance_km([1.0, 3.0, 5.0, 20.0])
    assert np.allclose(distances, [1.0, 3.0, 5.0, 20.0])


def test_duriscoe_exponent_increases_with_distance():
    values = duriscoe_alpha([1.0, 5.0, 20.0, 100.0, 300.0])
    assert np.all(np.diff(values) > 0)
    assert values[0] < 1.0
    assert values[-1] > 2.0


def test_ranking_complete_and_unique():
    out = rank_zones(sample())
    assert len(out) == 3
    assert out["priority_rank"].nunique() == 3
    assert set(out["model_version"]) == {MODEL_VERSION}


def test_reduction_scales_benefit():
    a = rank_zones(sample(), reduction_pct=10)
    b = rank_zones(sample(), reduction_pct=20)
    merged = a[["zone_id", "marginal_benefit"]].merge(
        b[["zone_id", "marginal_benefit"]], on="zone_id", suffixes=("_10", "_20")
    )
    ratio = merged["marginal_benefit_20"] / merged["marginal_benefit_10"]
    assert ((ratio - 2.0).abs() < 1e-10).all()


def test_brightness_not_necessarily_priority():
    out = rank_zones(sample())
    brightest = out.loc[out["brightness_rank"].idxmin(), "zone_id"]
    priority = out.loc[out["priority_rank"].idxmin(), "zone_id"]
    assert brightest != priority


def test_contribution_is_finite_at_zero_distance():
    val = contribution_index([10.0], [0.0])
    assert np.isfinite(val[0])
    assert val[0] > 0


def test_screening_does_not_modify_main_ranking():
    df = pd.DataFrame({
        "zone_id": ["clear", "blocked"],
        "latitude": [-30.0, -30.0],
        "longitude": [-70.8, -70.8],
        "radiance": [10.0, 10.0],
        "distance_km": [20.0, 20.0],
        "terrain_barrier_m": [0.0, 1000.0],
        "terrain_screening_angle_deg": [0.0, 3.0],
    })
    out = rank_zones(df)
    clear = out.loc[out.zone_id == "clear"].iloc[0]
    blocked = out.loc[out.zone_id == "blocked"].iloc[0]
    assert clear.marginal_benefit == blocked.marginal_benefit
    assert clear.priority_rank == blocked.priority_rank
    assert blocked.screening_status == "Barrera detectada"


def test_strict_screening_sensitivity_zeros_blocked_path():
    df = pd.DataFrame({
        "zone_id": ["clear", "blocked"],
        "latitude": [-30.0, -30.0],
        "longitude": [-70.8, -70.8],
        "radiance": [10.0, 12.0],
        "distance_km": [20.0, 20.0],
        "terrain_barrier_m": [0.0, 500.0],
        "terrain_screening_angle_deg": [0.0, 2.0],
    })
    out = rank_zones(df)
    blocked = out.loc[out.zone_id == "blocked"].iloc[0]
    clear = out.loc[out.zone_id == "clear"].iloc[0]
    assert blocked.marginal_benefit > 0
    assert blocked.marginal_benefit_strict_screening == 0
    assert clear.marginal_benefit_strict_screening > 0


def test_missing_profile_is_reported_not_invented():
    out = rank_zones(sample())
    assert (~out["screening_profile_available"]).all()
    assert set(out["screening_status"]) == {"No evaluado"}
    assert out["terrain_screening_angle_deg"].isna().all()
