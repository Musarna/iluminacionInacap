from __future__ import annotations

import io
import pandas as pd


class ServicioExportacion:
    @staticmethod
    def ranking_csv(resultado: pd.DataFrame, *, site_id: str) -> bytes:
        out = resultado.copy()
        out.insert(0, "site_id", site_id)
        buffer = io.StringIO()
        out.to_csv(buffer, index=False)
        return buffer.getvalue().encode("utf-8")
