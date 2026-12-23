import json
from hashlib import sha256
from io import BytesIO

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from services.api.evidence import EvidenceStore
from services.api.lcluc_boundaries import SNAPSHOT_SHA256
from services.api.lcluc_cases import pinned_bytes
from services.api.lcluc_province_optical import PREFIX, mount_province_optical
from services.lcluc.province_esri_preview import OUTPUT as ESRI_DISPLAY
from services.lcluc.province_optical_contract import SCHEMA, index_path


def test_province_manifest_uses_shared_layers_and_requires_the_same_boundary(tmp_path):
    region = "east_java"
    optical = index_path(region)
    optical_file = tmp_path / optical
    optical_file.parent.mkdir(parents=True)
    preview = optical.parent / "image.png"
    target = BytesIO()
    Image.new("RGBA", (120, 80), (242, 32, 128, 255)).save(target, "PNG")
    image = target.getvalue()
    (tmp_path / preview).write_bytes(image)
    pin = {"path": preview.as_posix(), "sha256": sha256(image).hexdigest(), "bytes": len(image)}
    spatial_identity = {"region": region, "boundary_sha256": SNAPSHOT_SHA256, "bounds": [1, 2, 3, 4]}
    annual = tmp_path / ESRI_DISPLAY / region / "index.json"
    annual.parent.mkdir(parents=True)
    annual.write_text(json.dumps(spatial_identity))
    optical_file.write_text(json.dumps({
        **spatial_identity,
        "schema_version": SCHEMA,
        "preview_resolution_map_m": 216,
        "sensors": {"sentinel-2": {"2024": {"layers": {"natural": pin, "cir": pin}}}},
        "changes": {"sentinel-2": {"2023-2024": pin}},
    }))

    app = FastAPI()
    mount_province_optical(app, EvidenceStore(tmp_path, tmp_path / "unused", "unused"), pinned_bytes)
    client = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 55001))
    catalog = client.get(f"{PREFIX}/{region}").json()
    assert set(catalog["sensors"]["sentinel-2"]["2024"]["layers"]) == {"natural", "infrared"}
    infrared = catalog["sensors"]["sentinel-2"]["2024"]["layers"]["infrared"]
    assert client.get(infrared).content == image
    assert Image.open(BytesIO(client.get(infrared, params={"thumbnail": 1}).content)).size == (72, 48)
    assert client.get(catalog["changes"]["sentinel-2"]["2023-2024"]).content == image
    assert client.get(f"{PREFIX}/{region}/sentinel-2/2023/natural").status_code == 404
    assert client.get(f"{PREFIX}/gorontalo").status_code == 404

    annual.write_text(json.dumps({**spatial_identity, "bounds": [1, 2, 5, 6]}))
    assert client.get(f"{PREFIX}/{region}").status_code == 409
