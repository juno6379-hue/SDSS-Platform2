"""Answer scoped GeoLLM coverage questions from the registered GIS result."""

import re
from typing import Literal

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from services.datahub.banten_gap_review import latest_report

from .banten_gap_review import HEADERS
from .operation_lineage import _connection_errors, _principal

TERMS = {
    "ko": ("피복률", "공백", "구름"),
    "id": ("cakupan", "celah", "awan"),
    "en": ("coverage", "gap", "cloud"),
}
LABELS = {
    "ko": ("반텐 Sentinel-2 유효 피복률", "기존 동년 영상 보완 전후", "독립 분류 정확도 미산정"),
    "id": ("Cakupan valid Sentinel-2 Banten", "Sebelum dan sesudah penambahan citra setahun", "Akurasi independen belum diukur"),
    "en": ("Valid Sentinel-2 coverage in Banten", "Before and after adding same-year imagery", "Independent classification accuracy unmeasured"),
}


class CoverageQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    locale: Literal["ko", "id", "en"]
    question: str = Field(min_length=5, max_length=300)


def mount_gee_coverage_query(app):
    @app.post("/api/v1/datahub/gee/coverage/query")
    def query_coverage(body: CoverageQuestion, request: Request):
        store, institution = _principal(request)
        question = body.question.casefold()
        years = [int(year) for year in re.findall(r'(?<!\d)(?:19|20)\d{2}(?!\d)', question)]
        if (len(years) != 1 or years[0] not in (2021, 2022, 2025)
                or not any(name in question for name in ("banten", "반텐"))
                or not any(term in question for term in TERMS[body.locale])
                or any(term in question for term in (
                    "landsat", "mapbiomas", "worldcover", "esri", "klhk", "정확도", "accuracy", "akurasi",
                ))):
            raise HTTPException(422, detail="GEE_COVERAGE_QUERY_OUT_OF_SCOPE")
        try:
            with store.transaction(institution) as tx:
                report = latest_report(tx, years[0])
        except _connection_errors():
            raise HTTPException(503, detail="BANTEN_AUDIT_STORAGE_UNAVAILABLE") from None
        if report is None:
            raise HTTPException(404, detail="BANTEN_AUDIT_NOT_REGISTERED")
        title, method, limitation = LABELS[body.locale]
        count = report["aoi_cells"]
        before = report["before"]["valid_cells"]
        after = report["after"]["valid_cells"]
        return JSONResponse({
            "schema": "sdss-gee-geollm-coverage/1",
            "locale": body.locale,
            "title": title,
            "summary": f"{method} ({report['year']}): {before / count:.2%} → {after / count:.2%}",
            "limitation": limitation,
            "result": report,
        }, headers=HEADERS)
