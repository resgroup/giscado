import pytest

from giscado._internals.to_geojson import esri_rings_to_geojson_geometry


class TestEsriRingsToGeojsonGeometry:

    def test_none_on_missing_rings(self):
        assert esri_rings_to_geojson_geometry({}) is None

    def test_none_on_empty_rings(self):
        assert esri_rings_to_geojson_geometry({"rings": []}) is None

    def test_simple_polygon(self):
        rings = [[[0, 0], [1, 0], [1, 1], [0, 1]]]
        result = esri_rings_to_geojson_geometry({"rings": rings})
        assert result is not None
        assert result["type"] == "Polygon"
        assert len(result["coordinates"]) == 1

    def test_polygon_with_hole(self):
        outer = [[0, 0], [10, 0], [10, 10], [0, 10]]
        hole  = [[3, 3], [3, 7], [7, 7], [7, 3]]
        result = esri_rings_to_geojson_geometry({"rings": [outer, hole]})
        assert result is not None
        assert result["type"] == "Polygon"
        assert len(result["coordinates"]) == 2  # outer + one hole

    def test_multipolygon_two_outer_rings(self):
        square_a = [[0, 0], [1, 0], [1, 1], [0, 1]]
        square_b = [[5, 5], [6, 5], [6, 6], [5, 6]]
        result = esri_rings_to_geojson_geometry({"rings": [square_a, square_b]})
        assert result is not None
        assert result["type"] == "MultiPolygon"
        assert len(result["coordinates"]) == 2

    def test_output_rings_are_closed(self):
        rings = [[[0, 0], [1, 0], [1, 1], [0, 1]]]
        result = esri_rings_to_geojson_geometry({"rings": rings})
        outer = result["coordinates"][0]
        assert outer[0] == outer[-1]
