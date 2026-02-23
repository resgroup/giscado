from .gis import (
    ToolboxGIS,
    ToolboxLayer,
    ToolboxFeature,
)

from .messaging import MessageHandler


class OutputLayer:
    def __init__(
        self,
        workspace_id: str,
        gis: ToolboxGIS,
        layer: ToolboxLayer,
        message_handler: MessageHandler,
    ) -> None:

        if gis is None:
            raise ValueError("GIS cannot be None.")

        if layer is None:
            raise ValueError("layer cannot be None.")

        if not isinstance(gis, ToolboxGIS):
            raise ValueError("GIS must be an instance of ToolboxGIS.")

        if not isinstance(layer, ToolboxLayer):
            raise ValueError("layer must be an instance of ToolboxLayer.")

        if layer.read_only:
            raise ValueError("Output layer must be writable.")

        if not workspace_id:
            raise ValueError("workspace_id cannot be empty.")

        self.workspace_id = workspace_id
        self._gis = gis
        self._layer = layer
        self._message_handler = message_handler

        self.geometry_definition = layer.geometry_definition

    def add_feature(self, feature: ToolboxFeature) -> bool:

        if feature is None:
            self._message_handler.error("Feature cannot be None.")
            return False

        # check feature geometry type
        if feature.geometry_definition != self.geometry_definition:
            self._message_handler.error(
                f"Feature geometry type '{feature.geometry_definition}' does not match OutputLayer geometry type '{self.geometry_definition}'."
            )
            return False

        if feature.contains("workspace_id"):
            workspace_id = feature["workspace_id"]
        else:
            workspace_id = None

        if workspace_id is None:
            feature["workspace_id"] = self.workspace_id

        if workspace_id != self.workspace_id:
            self._message_handler.error(
                f"Feature workspace_id '{workspace_id}' does not match OutputLayer workspace_id '{self.workspace_id}'."
            )
            return False

        return self._layer.add_feature(feature)

    def delete_for_workspace(self) -> bool:

        self._layer.delete_features(
            where=f"workspace_id = '{self.workspace_id}'",
        )

        return True

    # def _verify_feature(
    #     self,
    #     feature: Feature,
    #     message_handler: MessageHandler,
    # ) -> bool:

    #     if feature is None:
    #         message_handler.error("Feature cannot be None.")
    #         return False

    #     if feature.attributes is None:
    #         message_handler.error("Feature does not have attributes")
    #         return False

    #     if "workspace_id" not in feature.attributes:
    #         message_handler.error("feature missing workspace_id attribute.")
    #         return False

    #     if feature.attributes["workspace_id"] is None:
    #         message_handler.error("feature has workspace_id attribute is None.")
    #         return False

    #     if type(feature.attributes["workspace_id"]) is not str:
    #         message_handler.error("feature has workspace_id attribute is not a string.")
    #         return False

    #     return True

    # def new_polygon(
    #     self,
    #     rings: list[list[list[float]]],
    #     message_handler: MessageHandler,
    # ) -> Polygon | None:

    #     if self.epsg is None:
    #         message_handler.error("Layer has no EPSG defined.")
    #         return None

    #     if not isinstance(rings, list):
    #         message_handler.error("rings must be a list of rings.")
    #         return None

    #     for i, ring in enumerate(rings):
    #         if not isinstance(ring, list):
    #             message_handler.error(f"ring[{i}] must be a list of coordinates")
    #             return None

    #         for j, coord in enumerate(ring):
    #             if not isinstance(coord, list) or len(coord) != 2 or not all(isinstance(v, (int, float)) for v in coord):
    #                 message_handler.error(f"ring[{i}][{j}] must be a list of two numbers [x, y]")
    #                 return None

    #     return Polygon(
    #         {
    #             "rings": rings,
    #             "spatialReference": {
    #                 "wkid": self.epsg,
    #             },
    #         }
    #     )

    # def _ensure_geometry(self, geometry: Geometry | dict[str, Any], message_handler: MessageHandler) -> Geometry | None:

    #     if geometry is None:
    #         return None

    #     if isinstance(geometry, Geometry):
    #         return geometry

    #     if not isinstance(geometry, dict):
    #         message_handler.error(f"Expected geometry dict or Geometry, got {type(geometry).__name__}")

    #     if "x" in geometry and "y" in geometry:
    #         return Point(geometry)

    #     if "rings" in geometry:
    #         return Polygon(geometry)

    #     if "paths" in geometry:
    #         return Polyline(geometry)

    #     message_handler.error("Unsupported or invalid geometry dictionary")
    #     return None
