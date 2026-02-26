from __future__ import annotations

from collections import deque
from copy import deepcopy
from typing import Any
from arcgis.gis import GIS
from arcgis.geometry.functions import union as esri_union
import logging


def dissolve_shared_edges(
    features: list[dict],
    gis: GIS,
    epsg: int,
    min_shared_edge_length: float = 0.0,
    keep_attributes: bool = True,
) -> list[dict]:
    """
    Dissolve polygons into connected components where polygons share an EDGE
    (shared boundary length > min_shared_edge_length). Corner-touch will NOT dissolve.
    """

    if not features:
        return []

    logging.info("Importing shapely.")

    try:
        from shapely.geometry import shape as shp_shape
        from shapely.strtree import STRtree
    except Exception as e:
        raise RuntimeError("dissolve_shared_edges requires shapely (pip install shapely)") from e

    logging.info("Shapely imported.")

    geoms: list[Any] = [f["geometry"] for f in features]
    shp = [shp_shape(g) for g in geoms]

    logging.info("Building spatial index.")
    tree = STRtree(shp)
    idx = {id(g): i for i, g in enumerate(shp)}

    def shares_edge(a, b) -> bool:
        aa = a if a.is_valid else a.buffer(0)
        bb = b if b.is_valid else b.buffer(0)
        return aa.boundary.intersection(bb.boundary).length > min_shared_edge_length

    logging.info("Finding shared edges and building adjacency list.")
    n = len(shp)
    adj: list[list[int]] = [[] for _ in range(n)]

    for i, gi in enumerate(shp):
        for cand in tree.query(gi):
            j = idx[id(cand)]
            if j <= i:
                continue
            if shares_edge(gi, cand):
                adj[i].append(j)
                adj[j].append(i)

    # connected components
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
