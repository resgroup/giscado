from __future__ import annotations

from typing import Any


def _close_ring(ring: list[list[float]]) -> list[list[float]]:
    if not ring or len(ring) < 3:
        return ring
    if ring[0] != ring[-1]:
        ring = ring + [ring[0]]
    return ring


def _signed_area(ring: list[list[float]]) -> float:
    # Assumes ring is closed
    area = 0.0
    for i in range(len(ring) - 1):
        x1, y1 = ring[i]
        x2, y2 = ring[i + 1]
        area += (x1 * y2) - (x2 * y1)
    return area / 2.0


def _ensure_winding(ring: list[list[float]], want_cw: bool) -> list[list[float]]:
    ring = _close_ring(ring)
    if len(ring) < 4:
        return ring

    # Positive signed area => CCW (typical planar coords)
    is_ccw = _signed_area(ring) > 0
    want_ccw = not want_cw

    if is_ccw != want_ccw:
        # Reverse while keeping closure correct
        ring = ring[:-1][::-1]
        ring = ring + [ring[0]]
    return ring


def _geojson_geometry_to_rings(
    geom: dict[str, Any],
    *,
    outer_rings_cw: bool = True,
) -> list[list[list[float]]]:
    """
    Convert a GeoJSON Polygon/MultiPolygon geometry dict to a flat list of rings.
    Ring winding is normalized (outer vs hole).
    """
    gtype = geom.get("type")
    coords = geom.get("coordinates")

    if gtype not in {"Polygon", "MultiPolygon"}:
        raise ValueError(f"Unsupported geometry type: {gtype!r} (expected Polygon or MultiPolygon)")

    rings: list[list[list[float]]] = []

    if gtype == "Polygon":
        polygon_rings: list[list[list[float]]] = coords or []
        if not polygon_rings:
            raise ValueError("Polygon has no coordinates")
        for i, r in enumerate(polygon_rings):
            rings.append(_ensure_winding(r, want_cw=outer_rings_cw if i == 0 else not outer_rings_cw))

    else:  # MultiPolygon
        multipoly: list[list[list[list[float]]]] = coords or []
        if not multipoly:
            raise ValueError("MultiPolygon has no coordinates")
        for poly in multipoly:
            if not poly:
                continue
            for i, r in enumerate(poly):
                rings.append(_ensure_winding(r, want_cw=outer_rings_cw if i == 0 else not outer_rings_cw))

    return rings


def geojson_feature_to_esri_point(
    feature: dict[str, Any],
    *,
    wkid: int | None = None,
) -> dict[str, Any]:
    """
    Convert ONE GeoJSON Feature (Point) to an ESRI point geometry dict.
    """

    geom = feature.get("geometry") or {}
    gtype = geom.get("type")
    coords = geom.get("coordinates")

    if gtype != "Point":
        raise ValueError(f"Unsupported geometry type: {gtype!r} (expected Point)")

    if not isinstance(coords, list) or len(coords) < 2:
        raise ValueError("Invalid Point coordinates")

    esri: dict[str, Any] = {"x": coords[0], "y": coords[1]}
    if wkid is not None:
        esri["spatialReference"] = {"wkid": int(wkid)}
    return esri


def geojson_feature_to_esri_polygon(
    feature: dict[str, Any],
    *,
    wkid: int | None = None,
    outer_rings_cw: bool = True,
) -> dict[str, Any]:
    """
    Convert ONE GeoJSON Feature (Polygon or MultiPolygon) to an ESRI polygon geometry dict.
    """
    geom = feature.get("geometry") or {}
    rings = _geojson_geometry_to_rings(geom, outer_rings_cw=outer_rings_cw)

    esri: dict[str, Any] = {"rings": rings}
    if wkid is not None:
        esri["spatialReference"] = {"wkid": int(wkid)}
    return esri


def geojson_feature_to_esri_polyline(
    feature: dict[str, Any],
    *,
    wkid: int | None = None,
) -> dict[str, Any]:
    """
    Convert ONE GeoJSON Feature (LineString or MultiLineString) to an ESRI polyline geometry dict.
    """
    geom = feature.get("geometry") or {}
    gtype = geom.get("type")
    coords = geom.get("coordinates")

    if gtype not in {"LineString", "MultiLineString"}:
        raise ValueError(f"Unsupported geometry type: {gtype} (expected LineString or MultiLineString)")

    if not isinstance(coords, list) or not coords:
        raise ValueError("Invalid LineString/MultiLineString coordinates")

    if gtype == "LineString":
        paths = [coords]
    elif gtype == "MultiLineString":
        paths = coords
    else:
        raise ValueError(f"Unsupported geometry type: {gtype} (expected LineString or MultiLineString)")

    esri: dict[str, Any] = {"paths": paths}

    if wkid is not None:
        esri["spatialReference"] = {"wkid": int(wkid)}

    return esri


def geojson_features_to_esri_multipart_polygon(
    features: list[dict[str, Any]],
    *,
    wkid: int | None = None,
    outer_rings_cw: bool = True,
) -> dict[str, Any]:
    """
    Convert MANY GeoJSON Features into ONE ESRI multipart polygon geometry dict.

    - Accepts a list of GeoJSON Feature dicts, each with Polygon or MultiPolygon geometry.
    - Returns a single ESRI polygon geometry with all rings flattened into one "rings" list.
    """
    all_rings: list[list[list[float]]] = []

    for feat in features:
        geom = feat.get("geometry") or {}
        if not geom:
            continue
        all_rings.extend(_geojson_geometry_to_rings(geom, outer_rings_cw=outer_rings_cw))

    if not all_rings:
        raise ValueError("No Polygon/MultiPolygon rings found in provided features")

    esri: dict[str, Any] = {"rings": all_rings}
    if wkid is not None:
        esri["spatialReference"] = {"wkid": int(wkid)}
    return esri


def geojson_to_esri_polygon(
    feature_or_features: dict[str, Any] | list[dict[str, Any]],
    *,
    wkid: int | None = None,
    outer_rings_cw: bool = True,
    combine_features: bool = False,
) -> dict[str, Any]:
    """
    Convenience wrapper:
    - Pass a single Feature -> ESRI polygon
    - Pass list[Feature] + combine_features=True -> one ESRI multipart polygon
    """
    if isinstance(feature_or_features, list):
        if not combine_features:
            raise ValueError("Got a list of features; set combine_features=True to merge into one ESRI geometry.")
        return geojson_features_to_esri_multipart_polygon(feature_or_features, wkid=wkid, outer_rings_cw=outer_rings_cw)

    # single feature
    return geojson_feature_to_esri_polygon(feature_or_features, wkid=wkid, outer_rings_cw=outer_rings_cw)
