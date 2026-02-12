from typing import Any

from arcgis.features import FeatureLayer, Feature
from arcgis.geometry import Geometry, Polygon, Point, Polyline

from ._internals.gis.geodesy import Geodesy
from ._internals.gis.helpers import (
    add_feature,
    check_feature_delete_success,
    update_feature,
)

from .messaging import MessageHandler


class ToolboxLayer:
    def __init__(
        self,
        geodesy: Geodesy,
        feature_layer: FeatureLayer,
    ) -> None:

        if feature_layer is None:
            raise ValueError("Feature layer cannot be None.")

        if geodesy is None:
            raise ValueError("Geodesy cannot be None.")

        self._geodesy = geodesy
        self.feature_layer = feature_layer

        self.epsg_valid, self.epsg = geodesy.get_layer_epsg(
            feature_layer,
        )

    def delete_for_development_area(
        self,
        development_area_id: str,
        message_handler: MessageHandler,
    ) -> bool:

        where = f"development_area_id = '{development_area_id}'"
        res = self.feature_layer.delete_features(where=where)

        if not check_feature_delete_success(res):
            return False

        return True

    def _verify_feature(
        self,
        feature: Feature,
        message_handler: MessageHandler,
    ) -> bool:

        if feature is None:
            message_handler.error("Feature cannot be None.")
            return False

        if feature.attributes is None:
            message_handler.error("Feature does not have attributes")
            return False

        if "development_area_id" not in feature.attributes:
            message_handler.error("feature missing development_area_id attribute.")
            return False

        if feature.attributes["development_area_id"] is None:
            message_handler.error("feature has development_area_id attribute is None.")
            return False

        if type(feature.attributes["development_area_id"]) is not str:
            message_handler.error("feature has development_area_id attribute is not a string.")
            return False

        return True

    def add_feature(
        self,
        feature: Feature,
        message_handler: MessageHandler,
    ) -> bool:

        if not self._verify_feature(feature, message_handler):
            return False

        return add_feature(
            layer=self.feature_layer,
            feature=feature,
        )

    def update_feature(
        self,
        feature: Feature,
        message_handler: MessageHandler,
    ) -> bool:

        if not self._verify_feature(feature, message_handler):
            return False

        return update_feature(
            layer=self.feature_layer,
            feature=feature,
        )

    def get_single_feature(
        self,
        development_area_id: str,
        message_handler: MessageHandler,
    ) -> Feature | None:

        where = f"development_area_id = '{development_area_id}'"

        message_handler.info(f"Querying for single feature from layer {self.feature_layer.url} with where clause: {where}")

        result = self.feature_layer.query(
            where=where,
            out_fields="*",
            return_geometry=True,
        )

        if not result:
            message_handler.error("Failed to query layer.")
            return None

        features = result.features

        if not features or len(features) == 0:
            message_handler.error("No features found.")
            return None

        if len(features) > 1:
            message_handler.error("Multiple features found.")
            return None

        return features[0]

    def new_feature(
        self,
        geometry: Geometry | dict[str, Any],
        attributes: dict[str, Any],
        message_handler: MessageHandler,
    ) -> Feature | None:

        geometry_obj = self._ensure_geometry(geometry, message_handler)

        if geometry_obj is None:
            message_handler.error("Invalid geometry provided.")
            return None

        if geometry_obj.spatialReference is None:
            message_handler.error("Geometry does not have a spatial reference.")
            return None

        if "wkid" not in geometry_obj.spatialReference:
            message_handler.error("Geometry spatial reference does not have a wkid.")
            return None

        if geometry_obj.spatialReference.get("wkid") != self.epsg:
            message_handler.error("Geometry spatial reference does not match layer EPSG.")
            return None

        if attributes is None:
            message_handler.error("Attributes cannot be None.")
            return None

        return Feature(
            geometry=geometry_obj,
            attributes=attributes,
        )

    def new_polygon(
        self,
        rings: list[list[list[float]]],
        message_handler: MessageHandler,
    ) -> Polygon | None:

        if self.epsg is None:
            message_handler.error("Layer has no EPSG defined.")
            return None

        if not isinstance(rings, list):
            message_handler.error("rings must be a list of rings.")
            return None

        for i, ring in enumerate(rings):
            if not isinstance(ring, list):
                message_handler.error(f"ring[{i}] must be a list of coordinates")
                return None

            for j, coord in enumerate(ring):
                if not isinstance(coord, list) or len(coord) != 2 or not all(isinstance(v, (int, float)) for v in coord):
                    message_handler.error(f"ring[{i}][{j}] must be a list of two numbers [x, y]")
                    return None

        return Polygon(
            {
                "rings": rings,
                "spatialReference": {
                    "wkid": self.epsg,
                },
            }
        )

    def new_point(
        self,
        x: float,
        y: float,
        message_handler: MessageHandler,
    ) -> Point | None:

        if self.epsg is None:
            message_handler.error("Layer has no EPSG defined.")
            return None

        if not isinstance(x, float):
            message_handler.error("x must be a float.")
            return None

        if not isinstance(y, float):
            message_handler.error("y must be a float.")
            return None

        return Point(
            {
                "x": x,
                "y": y,
                "spatialReference": {
                    "wkid": self.epsg,
                },
            }
        )

    def _ensure_geometry(self, geometry: Geometry | dict[str, Any], message_handler: MessageHandler) -> Geometry | None:

        if geometry is None:
            return None

        if isinstance(geometry, Geometry):
            return geometry

        if not isinstance(geometry, dict):
            message_handler.error(f"Expected geometry dict or Geometry, got {type(geometry).__name__}")

        if "x" in geometry and "y" in geometry:
            return Point(geometry)

        if "rings" in geometry:
            return Polygon(geometry)

        if "paths" in geometry:
            return Polyline(geometry)

        message_handler.error("Unsupported or invalid geometry dictionary")
        return None
