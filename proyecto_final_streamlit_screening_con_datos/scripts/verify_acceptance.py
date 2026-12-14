"""Genera evidencia reproducible para rendimiento y repetibilidad del motor."""
from __future__ import annotations

import json
from pathlib import Path
import statistics
import time
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import MODEL_VERSION
from src.datos.repositorios import CSVRepository
from src.servicios.analisis import ServicioAnalisis
from src.servicios.escenarios import ServicioEscenarios


def main() -> None:
    df, warnings = ServicioAnalisis(CSVRepository()).validar_datos_minimos("tololo")
    if "contains_site" in df.columns and df["contains_site"].fillna(False).any():
        candidates = df.loc[~df["contains_site"].fillna(False)].copy()
    else:
        candidates = df.copy()

    service = ServicioEscenarios()
    times, outputs = [], []
    for _ in range(10):
        t0 = time.perf_counter()
        out = service.simular(candidates, reduction_pct=20)
        times.append((time.perf_counter() - t0) * 1000.0)
        outputs.append(out[["zone_id", "priority_rank", "marginal_benefit"]].copy())

    reproducible = all(outputs[0].equals(x) for x in outputs[1:])
    profile_coverage = 100.0 * out["screening_profile_available"].mean()
    report = {
        "model_version": MODEL_VERSION,
        "zones": len(candidates),
        "runs": 10,
        "median_ms": statistics.median(times),
        "max_ms": max(times),
        "hu08_target_ms": 10000,
        "hu08_pass": max(times) <= 10000,
        "hu09_reproducible": reproducible,
        "screening_profile_coverage_pct": round(profile_coverage, 2),
        "screening_detected_zones": int(out["screening_detected"].sum()),
        "data_warnings": warnings,
        "note": "Mide el motor local; no incluye red/PostGIS. El screening no altera el ranking principal.",
    }
    Path("evidence").mkdir(exist_ok=True)
    Path("evidence/acceptance_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
