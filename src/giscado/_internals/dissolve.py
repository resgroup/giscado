from __future__ import annotations
from typing import Any
from collections import deque
from copy import deepcopy
from arcgis.gis import GIS
from arcgis.geometry import Geometry
from arcgis.geometry.functions import union as esri_union
import logging

import shapely
from shapely.geometry import shape as shp_shape
from shapely.strtree import STRtree


def dissolve_shared_edges(
    features: list[dict],
    gis: GIS,
    epsg: int,
    min_shared_edge_length: float = 0.0,
    keep_attributes: bool = True,
) -> list[dict] | None:
    """
    Dissolve polygons into connected components where polygons share an EDGE
    (shared boundary length > min_shared_edge_length). Corner-touch will NOT dissolve.
    """

    if not features:
        return []

    if len(features) == 1:
        return features

    logging.info(f"Shapely imported: {shapely.__version__}.")

    shp: list[Any] = []
    geoms: list[Geometry] = []

    for i, feature in enumerate(features):
        try:
            geom = Geometry(feature.get("geometry"))
            geoms.append(geom)
        except Exception as e:
            logging.error(f"Feature {i} failed ESRI geometry creation: {e}")
            return None

    for i, geom in enumerate(geoms):

        try:
            s = geom.as_shapely
        except Exception as e:
            logging.error(f"Feature {i} failed ESRI→shapely conversion: {e}")
            return None

        if s is None:
            logging.error(f"Feature {i} converted to None shapely geometry")
            return None

        if s.is_empty:
            logging.error(f"Feature {i} produced empty shapely geometry")
            return None

        if not s.geom_type.endswith("Polygon"):
            logging.error(f"Feature {i} is not polygon geometry: {s.geom_type}")
            return None

    shp.append(s)

    logging.info("Building spatial index.")
    tree = STRtree(shp)
    # idx = {id(g): i for i, g in enumerate(shp)}

    def shares_edge(a, b) -> bool:
        aa = a if a.is_valid else a.buffer(0)
        bb = b if b.is_valid else b.buffer(0)
        return aa.boundary.intersection(bb.boundary).length > min_shared_edge_length

    logging.info("Finding shared edges and building adjacency list.")
    n = len(shp)
    adj: list[list[int]] = [[] for _ in range(n)]

    # for i, gi in enumerate(shp):
    #     for cand in tree.query(gi):
    #         j = idx[id(cand)]
    #         if j <= i:
    #             continue
    #         if shares_edge(gi, cand):
    #             adj[i].append(j)
    #             adj[j].append(i)

    for i, gi in enumerate(shp):
        hits = tree.query(gi)
        for j in hits:
            if j <= i:
                continue
            cand = shp[j]
            if shares_edge(gi, cand):
                adj[i].append(j)
                adj[j].append(i)

    logging.info("Finding connected components.")
    seen = [False] * n
    comps: list[list[int]] = []

    for i in range(n):
        if seen[i]:
            continue
        q = deque([i])
        seen[i] = True
        comp = [i]
        while q:
            u = q.popleft()
            for v in adj[u]:
                if not seen[v]:
                    seen[v] = True
                    q.append(v)
                    comp.append(v)
        comps.append(comp)

    logging.info(f"Found {len(comps)} connected components. Merging geometries.")
    out: list[dict] = []
    for comp in comps:
        merged_geom = esri_union(
            geometries=[geoms[k] for k in comp],
            spatial_ref=str(epsg),
            gis=gis,
        )
        attrs = deepcopy(features[comp[0]].get("attributes", {})) if keep_attributes else {}
        out.append({"geometry": merged_geom, "attributes": attrs})

    return out
