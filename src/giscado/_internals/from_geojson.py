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

    # Positive signed area => CCW (for typical x/y planar coords)
    is_ccw = _signed_area(ring) > 0
    want_ccw = not want_cw

    if is_ccw != want_ccw:
        # Reverse while keeping closure correct
        ring = ring[:-1][::-1]
        ring = ring + [ring[0]]
    return ring


def geojson_feature_to_esri_polygon(
    feature: dict[str, Any],
    *,
    wkid: int | None = None,
    outer_rings_cw: bool = True,
) -> dict[str, Any]:
    """
    Convert a GeoJSON Feature (Polygon or MultiPolygon) to an ESRI polygon geometry dict.

    Parameters
    ----------
    feature:
        GeoJSON Feature dict (expects feature["geometry"]).
    wkid:
        Optional EPSG/WKID to include as spatialReference.wkid (e.g. 5071).
    outer_rings_cw:
        If True, force outer rings clockwise and holes counter-clockwise (common ESRI convention).
        If False, force outer rings counter-clockwise and holes clockwise.

    Returns
    -------
    ESRI geometry dict: {"rings": [...], "spatialReference": {"wkid": ...}}
    """
    geom = feature.get("geometry") or {}
    gtype = geom.get("type")
    coords = geom.get("coordinates")

    if gtype not in {"Polygon", "MultiPolygon"}:
        raise ValueError(f"Unsupported geometry type: {gtype!r} (expected Polygon or MultiPolygon)")

    rings: list[list[list[float]]] = []

    if gtype == "Polygon":
        # coords: [ring, hole, hole...]
        polygon_rings: list[list[list[float]]] = coords or []
        if not polygon_rings:
            raise ValueError("Polygon has no coordinates")
        for i, r in enumerate(polygon_rings):
            rings.append(_ensure_winding(r, want_cw=outer_rings_cw if i == 0 else not outer_rings_cw))

    else:  # MultiPolygon
        # coords: [ [ [ring, hole...], ... ], ... ]
        multipoly: list[list[list[list[float]]]] = coords or []
        if not multipoly:
            raise ValueError("MultiPolygon has no coordinates")
        for poly in multipoly:
            if not poly:
                continue
            for i, r in enumerate(poly):
                rings.append(_ensure_winding(r, want_cw=outer_rings_cw if i == 0 else not outer_rings_cw))

    esri: dict[str, Any] = {"rings": rings}
    if wkid is not None:
        esri["spatialReference"] = {"wkid": int(wkid)}
    return esri
