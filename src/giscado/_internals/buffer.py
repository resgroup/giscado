from __future__ import annotations

from copy import deepcopy

from arcgis.gis import GIS
from arcgis.features import Feature
from arcgis.geometry.functions import buffer as esri_buffer


def buffer(
    features: list[dict],
    gis: GIS,
    epsg: int,
    distance: float,
    unit: str = "esriMeters",
    keep_attributes: bool = True,
) -> list[dict]:

    if not features:
        return []

    geoms = [f["geometry"] for f in features if f.get("geometry")]

    buffered = esri_buffer(
        geometries=geoms,
        in_sr=epsg,
        distances=[float(distance)],
        unit=unit,
        out_sr=epsg,
        gis=gis,
    )

    if isinstance(buffered, dict):
        out_geoms = buffered.get("geometries", [])
    else:
        out_geoms = buffered

    out = []

    for i, g in enumerate(out_geoms):
        attrs = deepcopy(features[i].get("attributes", {})) if keep_attributes else {}
        out.append(Feature(geometry=g, attributes=attrs).as_dict)

    return out
