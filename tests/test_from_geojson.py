import pytest

from giscado._internals.from_geojson import (
    geojson_feature_to_esri_point,
    geojson_feature_to_esri_polygon,
    geojson_feature_to_esri_polyline,
    geojson_features_to_esri_multipart_polygon,
    geojson_to_esri_polygon,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

CCW_SQUARE = [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]


def _feature(geometry):
    return {"type": "Feature", "geometry": geometry, "properties": {}}


def _polygon(coords):
    return _feature({"type": "Polygon", "coordinates": coords})


def _multipolygon(coords):
    return _feature({"type": "MultiPolygon", "coordinates": coords})


def _linestring(coords):
    return _feature({"type": "LineString", "coordinates": coords})


def _multilinestring(coords):
    return _feature({"type": "MultiLineString", "coordinates": coords})


def _point(coords):
    return _feature({"type": "Point", "coordinates": coords})


# ---------------------------------------------------------------------------
# geojson_feature_to_esri_point
# ---------------------------------------------------------------------------

class TestGeojsonFeatureToEsriPoint:

    def test_basic(self):
        result = geojson_feature_to_esri_point(_point([10.0, 20.0]))
        assert result["x"] == 10.0
        assert result["y"] == 20.0
        assert "spatialReference" not in result

    def test_with_wkid(self):
        result = geojson_feature_to_esri_point(_point([10.0, 20.0]), wkid=4326)
        assert result["spatialReference"] == {"wkid": 4326}

    def test_wrong_type_raises(self):
        with pytest.raises(ValueError, match="expected Point"):
            geojson_feature_to_esri_point(_linestring([[0, 0], [1, 1]]))

    def test_invalid_coords_raises(self):
        with pytest.raises(ValueError, match="Invalid Point coordinates"):
            geojson_feature_to_esri_point(_feature({"type": "Point", "coordinates": [1]}))


# ---------------------------------------------------------------------------
# geojson_feature_to_esri_polygon
# ---------------------------------------------------------------------------

class TestGeojsonFeatureToEsriPolygon:

    def test_basic_polygon(self):
        result = geojson_feature_to_esri_polygon(_polygon([CCW_SQUARE]))
        assert "rings" in result
        assert len(result["rings"]) == 1
        assert "spatialReference" not in result

    def test_with_wkid(self):
        result = geojson_feature_to_esri_polygon(_polygon([CCW_SQUARE]), wkid=27700)
        assert result["spatialReference"] == {"wkid": 27700}

    def test_multipolygon_feature(self):
        other = [[[5, 5], [6, 5], [6, 6], [5, 6], [5, 5]]]
        result = geojson_feature_to_esri_polygon(_multipolygon([[CCW_SQUARE], other]))
        assert len(result["rings"]) == 2

    def test_polygon_with_hole(self):
        hole = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8], [0.2, 0.2]]
        result = geojson_feature_to_esri_polygon(_polygon([CCW_SQUARE, hole]))
        assert len(result["rings"]) == 2

    def test_rings_are_closed(self):
        open_ring = [[0, 0], [1, 0], [1, 1], [0, 1]]
        result = geojson_feature_to_esri_polygon(_polygon([open_ring]))
        ring = result["rings"][0]
        assert ring[0] == ring[-1]


# ---------------------------------------------------------------------------
# geojson_feature_to_esri_polyline
# ---------------------------------------------------------------------------

class TestGeojsonFeatureToEsriPolyline:

    def test_linestring(self):
        result = geojson_feature_to_esri_polyline(_linestring([[0, 0], [1, 1], [2, 0]]))
        assert "paths" in result
        assert result["paths"] == [[[0, 0], [1, 1], [2, 0]]]

    def test_multilinestring(self):
        result = geojson_feature_to_esri_polyline(_multilinestring([[[0, 0], [1, 1]], [[2, 2], [3, 3]]]))
        assert len(result["paths"]) == 2

    def test_with_wkid(self):
        result = geojson_feature_to_esri_polyline(_linestring([[0, 0], [1, 1]]), wkid=4326)
        assert result["spatialReference"] == {"wkid": 4326}

    def test_wrong_type_raises(self):
        with pytest.raises(ValueError, match="expected LineString"):
            geojson_feature_to_esri_polyline(_point([0, 0]))


# ---------------------------------------------------------------------------
# geojson_features_to_esri_multipart_polygon
# ---------------------------------------------------------------------------

class TestGeojsonFeaturesToEsriMultipartPolygon:

    def test_two_features_merged(self):
        other = [[[5, 5], [6, 5], [6, 6], [5, 6], [5, 5]]]
        result = geojson_features_to_esri_multipart_polygon([_polygon([CCW_SQUARE]), _polygon(other)])
        assert len(result["rings"]) == 2

    def test_empty_list_raises(self):
        with pytest.raises(ValueError, match="No Polygon"):
            geojson_features_to_esri_multipart_polygon([])

    def test_with_wkid(self):
        result = geojson_features_to_esri_multipart_polygon([_polygon([CCW_SQUARE])], wkid=27700)
        assert result["spatialReference"] == {"wkid": 27700}


# ---------------------------------------------------------------------------
# geojson_to_esri_polygon (convenience wrapper)
# ---------------------------------------------------------------------------

class TestGeojsonToEsriPolygon:

    def test_single_feature(self):
        result = geojson_to_esri_polygon(_polygon([CCW_SQUARE]))
        assert "rings" in result

    def test_list_without_combine_raises(self):
        with pytest.raises(ValueError, match="combine_features=True"):
            geojson_to_esri_polygon([_polygon([CCW_SQUARE])])

    def test_list_with_combine(self):
        other = [[[5, 5], [6, 5], [6, 6], [5, 6], [5, 5]]]
        result = geojson_to_esri_polygon([_polygon([CCW_SQUARE]), _polygon(other)], combine_features=True)
        assert len(result["rings"]) == 2
