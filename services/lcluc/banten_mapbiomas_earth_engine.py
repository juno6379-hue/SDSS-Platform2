"""Probe Earth Engine and stage the fixed Banten MapBiomas 4.1 pilot."""

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

import rasterio
from shapely.geometry import box

from services.lcluc.banten_mapbiomas_pilot import (
    ASSET,
    BAND,
    BOUNDS,
    MAX_BYTES,
    YEAR,
    check_handoff,
    source_window,
)
from services.lcluc.province_esri import SNAPSHOT_SHA256, digest
from services.lcluc.province_optical_plan import boundary

ASSET_URL = f"https://earthengine.googleapis.com/v1/{ASSET}"
AFFINE_FIELDS = ("scaleX", "shearX", "translateX", "shearY", "scaleY", "translateY")


def _read_response(session, project, body=None, *, maximum=MAX_BYTES):
    url = ASSET_URL if body is None else ASSET_URL + ":getPixels"
    method = "GET" if body is None else "POST"
    with session.request(
        method, url, headers={"x-goog-user-project": project}, json=body,
        timeout=(10, 40), stream=True, allow_redirects=False,
    ) as response:
        if response.status_code == 403:
            first = next(response.iter_content(chunk_size=8192), b"")
            if b"not registered" in first[:8192].lower():
                raise ValueError("EARTH_ENGINE_PROJECT_NOT_REGISTERED")
        if response.status_code == 429:
            raise ValueError("PROVIDER_HTTP_429")
        if response.status_code != 200:
            raise ValueError(f"EARTH_ENGINE_{method}_HTTP_{response.status_code}")
        raw = bytearray()
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if len(raw) + len(chunk) > maximum:
                raise ValueError(f"EARTH_ENGINE_{method}_SIZE_LIMIT")
            raw.extend(chunk)
        if not raw:
            raise ValueError(f"EARTH_ENGINE_{method}_EMPTY")
        return bytes(raw)


def run(session, project, root, destination=None, *, expected=None, max_bytes=2 * MAX_BYTES):
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project):
        raise ValueError("EARTH_ENGINE_USE_CLOUD_PROJECT_ID")
    if not boundary(root, province="banten").covers(box(*BOUNDS)):
        raise ValueError("MAPBIOMAS_PILOT_ONEMAP_SCOPE_MISMATCH")
    if destination is not None and destination.exists():
        raise FileExistsError("EARTH_ENGINE_PILOT_DESTINATION_EXISTS")

    raw_metadata = _read_response(session, project, maximum=min(MAX_BYTES, max_bytes))
    metadata = json.loads(raw_metadata)
    crs, affine, (height, width) = source_window(metadata)
    native_crs = {"crsCode": crs.to_string()} if crs.to_epsg() else {"crsWkt": crs.to_wkt()}
    request = {
        "fileFormat": "GEO_TIFF",
        "bandIds": [BAND],
        "grid": {
            **native_crs,
            "dimensions": {"width": width, "height": height},
            "affineTransform": dict(zip(AFFINE_FIELDS, affine[:6], strict=True)),
        },
    }
    verified = {
        "project_id": project, "asset": ASSET, "band": BAND, "year": YEAR,
        "boundary_sha256": SNAPSHOT_SHA256, "scope": "banten_2024_pilot",
        "requested_bounds_wgs84": list(BOUNDS), "source_update_time": metadata["updateTime"],
        "metadata_verified_at_utc": datetime.now(timezone.utc).isoformat(),
        "metadata_status": "AUTHORIZED_SOURCE_CONFIRMED", "pixel_request": request,
        "pixel_response_byte_cap": MAX_BYTES,
    }
    if expected is not None and (
        expected["source_update_time"] != verified["source_update_time"]
        or expected["pixel_request"] != request
    ):
        raise ValueError("EARTH_ENGINE_ASSET_CHANGED_REPLAN_REQUIRED")
    if destination is None:
        return {**verified, "status": "METADATA_ONLY"}

    pixel_budget = min(MAX_BYTES, max_bytes - len(raw_metadata))
    if pixel_budget <= 0:
        raise ValueError("EARTH_ENGINE_PILOT_TRANSFER_BUDGET_EXHAUSTED")

    with TemporaryDirectory(dir=destination.parent, prefix=".banten-mapbiomas-") as temp:
        folder = Path(temp) / "intake"
        folder.mkdir()
        metadata_path = folder / "asset.json"
        metadata_path.write_bytes(raw_metadata)
        raw_path = folder / "raw.tif"
        raw_path.write_bytes(_read_response(session, project, request, maximum=pixel_budget))
        receipt = finalize_response(root, folder, verified, datetime.now(timezone.utc).isoformat())
        folder.rename(destination)
        return receipt


def finalize_response(root, folder, verified, acquired_at):
    """Validate a retained provider TIFF while keeping its bytes immutable."""
    metadata_path, raw_path = folder / "asset.json", folder / "raw.tif"
    analysis_path = raw_path
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"), rasterio.open(raw_path) as source:
        if (source.driver != "GTiff" or source.count != 1
                or source.nodata not in (None, 0, -32768)
                or (source.nodata == -32768 and source.dtypes[0] != "int16")):
            raise ValueError("EARTH_ENGINE_UNEXPECTED_NODATA_ENCODING")
        provider_nodata = source.nodata
        if provider_nodata is None:
            analysis_path = folder / "native-qc.tif"
            copyfile(raw_path, analysis_path)
            with rasterio.open(analysis_path, "r+") as analysis:
                analysis.nodata = 0
        elif provider_nodata == -32768:
            # Earth Engine can declare a signed INT16 fill value on the TIFF.
            # Translate just the structural mask to zero for the analysis copy.
            analysis_path = folder / "native-qc.tif"
            profile = source.profile | {"nodata": 0}
            with rasterio.open(analysis_path, "w", **profile) as analysis:
                analysis.write(source.read(1, masked=True).filled(0), 1)

    qc = check_handoff(root, metadata_path, analysis_path,
                       metadata_sha256=digest(metadata_path), raster_sha256=digest(analysis_path))
    receipt = {
        **verified, "status": "NATIVE_QC_PASSED", "acquired_at": acquired_at,
        "raw": {"file": raw_path.name, "sha256": digest(raw_path), "bytes": raw_path.stat().st_size},
        "provider_nodata": provider_nodata,
        "analysis_file": analysis_path.name, "analysis_qc": qc,
    }
    (folder / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, help="Approved Google Cloud project ID")
    parser.add_argument("--out", type=Path,
                        help="With an approved pilot transfer, save raw TIFF and QC in this new directory")
    args = parser.parse_args()
    try:
        import ee
        from google.auth.exceptions import GoogleAuthError
        from google.auth.transport.requests import AuthorizedSession
        from requests import RequestException
    except ImportError:
        parser.exit(2, "EARTH_ENGINE_PYTHON_SDK_REQUIRED\n")
    try:
        credentials = ee.data.get_persistent_credentials().with_quota_project(args.project)
        with AuthorizedSession(credentials) as session:
            report = run(session, args.project, Path.cwd(), args.out)
    except (GoogleAuthError, ee.EEException):
        parser.exit(2, "EARTH_ENGINE_LOCAL_AUTH_REQUIRED\n")
    except RequestException:
        parser.exit(2, "EARTH_ENGINE_REQUEST_FAILED\n")
    except (ValueError, OSError) as error:
        parser.exit(2, str(error) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
