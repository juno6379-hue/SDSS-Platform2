"""Operator-configured vector transport for official WFS and OGC collections."""

import os
import re
from urllib.parse import quote, urlsplit

from .collection_sources import CollectionBlocked, get_bytes, read_json

LAYER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,180}")


def configuration(protocol):
    prefix = "SDSS_DATAHUB_WFS" if protocol == "WFS" else "SDSS_DATAHUB_OGC"
    endpoint, layer = os.getenv(prefix + "_URL"), os.getenv(prefix + "_LAYER")
    if not endpoint and not layer:
        return None
    url = urlsplit(endpoint or "")
    trusted = {name.strip() for name in os.getenv("SDSS_DATAHUB_VECTOR_HOSTS", "").split(",")}
    if (url.scheme != "https" or url.netloc not in trusted or not url.hostname or url.port is not None
            or url.query or url.fragment or not layer or not LAYER.fullmatch(layer)):
        raise CollectionBlocked("OFFICIAL_VECTOR_ENDPOINT_CONFIGURATION_INVALID")
    return endpoint.rstrip("/"), layer


def metadata(protocol):
    configured = configuration(protocol)
    if not configured:
        return None
    endpoint, layer = configured
    if protocol == "WFS":
        from xml.etree import ElementTree

        root = ElementTree.fromstring(get_bytes(endpoint, {"service": "WFS", "request": "GetCapabilities",
                                                            "version": "2.0.0"}))
        names = {tag.findtext("./{*}Name") for tag in root.findall(".//{*}FeatureType")}
        if layer not in names:
            raise CollectionBlocked("CONFIGURED_WFS_LAYER_NOT_ADVERTISED")
        return {"endpoint": endpoint, "provider_id": layer, "provider_version": root.get("version")}
    record = read_json(get_bytes(f"{endpoint}/collections/{quote(layer, safe='')}"))
    if record.get("id") != layer:
        raise CollectionBlocked("CONFIGURED_OGC_COLLECTION_NOT_ADVERTISED")
    return {"endpoint": endpoint, "provider_id": layer, "title": record.get("title")}


def features(protocol, parsed, polygon, limit, maximum):
    endpoint, layer = parsed["endpoint"], parsed["provider_id"]
    bbox = ",".join(map(str, polygon.bounds))
    if protocol == "WFS":
        uri = endpoint
        params = {"service": "WFS", "request": "GetFeature", "version": "2.0.0",
                  "typeNames": layer, "count": limit, "outputFormat": "application/json",
                  "bbox": bbox + ",urn:ogc:def:crs:OGC::CRS84", "srsName": "urn:ogc:def:crs:OGC::CRS84"}
    else:
        uri = f"{endpoint}/collections/{quote(layer, safe='')}/items"
        params = {"bbox": bbox, "limit": limit}
    return get_bytes(uri, params, maximum=maximum)
