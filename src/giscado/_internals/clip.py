from __future__ import annotations

from copy import deepcopy
import logging

from arcgis.gis import GIS
from arcgis.geometry.functions import intersect as esri_intersect
from arcgis.geometry.functions import union as esri_union


def clip_polygons(
    features_to_clip: list[dict],
    clip_mask: list[dict],
    gis: GIS,
    epsg: int,
    keep_attributes: bool = True,
) -> list[dict] | None:
    """
    Clip polygons by a polygon mask.

    Equivalent to:
        polygons ∩ (union of clip_mask)

    Server-side geometry service implementation.
    """

    if not features_to_clip or not clip_mask:
        logging.info("No features to clip or no clip mask provided.")
        return None

    logging.info(
        f"Clipping {len(features_to_clip)} features with a clip mask of {len(clip_mask)} features."
    )

    poly_geoms = [f["geometry"] for f in features_to_clip if f.get("geometry")]
    mask_geoms = [f["geometry"] for f in clip_mask if f.get("geometry")]

    if not poly_geoms or not mask_geoms:
        return []

    # union mask
    logging.info("Unioning clip mask geometries.")
    mask_union = esri_union(
        spatial_ref=str(epsg),
        geometries=mask_geoms,
        gis=gis,
    )

    if isinstance(mask_union, (list, tuple)):

        if len(mask_union) > 1:
            logging.error(
                f"Union of clip mask produced multiple geometries ({len(mask_union)}); using the first one for clipping."
            )
            return None
        elif len(mask_union) == 0:
            logging.info("Union produced no geometries; nothing to clip.")
            return None
        else:
            mask_union = mask_union[0]

    if not mask_union:
        logging.info("Union produced no geometry; nothing to clip.")
        return []

    # intersect polygons with mask
    logging.info("Intersecting features with unioned clip mask.")
    clipped = esri_intersect(
        spatial_ref=epsg,
        geometries=poly_geoms,
        geometry=mask_union,
        gis=gis,
    )

    logging.info(
        f"Clipping complete. {len(clipped) if clipped else 0} features returned after clipping."
    )
    out: list[dict] = []

    for i, g in enumerate(clipped or []):
        if not g:
            continue
        if isinstance(g, dict) and not g.get("rings"):
            continue

        attrs = (
            deepcopy(features_to_clip[i].get("attributes", {}))
            if keep_attributes
            else {}
        )

        out.append({"geometry": g, "attributes": attrs})

    logging.info(f"Returning {len(out)} clipped features.")

    return out
