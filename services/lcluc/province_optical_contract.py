"""Storage and layer identifiers for province optical publications."""

from pathlib import Path

SCHEMA = "sdss-province-optical-display/1"
WEST_JAVA_LEGACY_SCHEMA = "sdss-west-java-optical-display/1"
LAYERS = {
    "sentinel-2": ("natural", "cir", "ndvi", "ndwi", "nbr", "quality"),
    "landsat": ("natural", "agriculture", "urban", "swir", "ndvi", "ndmi", "mndwi", "quality"),
}


def index_path(region):
    return Path("data/curated/explorer") / f"{region.replace('_', '-')}-province" / "optical/index.json"
