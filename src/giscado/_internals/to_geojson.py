def _close_ring(ring: list[list[float]]) -> list[list[float]]:
    if len(ring) < 3:
        return ring

    if ring[0] != ring[-1]:
        ring = ring + [ring[0]]

    return ring


def _signed_area(ring: list[list[float]]) -> float:
    area = 0.0
    for i in range(len(ring) - 1):
        x1, y1 = ring[i]
        x2, y2 = ring[i + 1]
        area += (x1 * y2) - (x2 * y1)
    return area / 2.0


def _point_in_ring(px: float, py: float, ring: list[list[float]]) -> bool:
    """Ray-casting point-in-polygon test for a single ring."""
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def esri_rings_to_geojson_geometry(esri_geom: dict) -> dict | None:
    rings: list[list[list[float]]] | None = esri_geom.get("rings")
    if not rings:
        return None

    # Close all rings
    rings = [_close_ring(r) for r in rings if r and len(r) >= 3]
    if not rings:
        return None

    # Determine orientation of largest ring
    areas = [_signed_area(r) for r in rings]
    largest_index = max(range(len(areas)), key=lambda i: abs(areas[i]))
    outer_sign = 1.0 if areas[largest_index] > 0 else -1.0

    outers: list[list[list[float]]] = []
    holes: list[list[list[float]]] = []

    for r, a in zip(rings, areas):
        if (a > 0) == (outer_sign > 0):
            outers.append(r)
        else:
            holes.append(r)

    assigned_holes: list[list[list[list[float]]]] = [[] for _ in outers]

    # Assign holes to containing outer polygon
    for h in holes:
        px, py = h[0][0], h[0][1]
        placed = False

        for i, outer in enumerate(outers):
            if _point_in_ring(px, py, outer):
                assigned_holes[i].append(h)
                placed = True
                break

        # If not contained in any outer ring, treat as another outer ring
        if not placed:
            outers.append(h)
            assigned_holes.append([])

    polygons = [
        [outer] + hole_list
        for outer, hole_list in zip(outers, assigned_holes)
    ]

    if len(polygons) == 1:
        return {"type": "Polygon", "coordinates": polygons[0]}

    return {"type": "MultiPolygon", "coordinates": [p for p in polygons]}
