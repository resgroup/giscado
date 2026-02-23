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

    def new_point(
        self,
        x: float,
        y: float,
    ) -> ToolboxFeature | None:

        if self.geometry_definition.geometry_type != "point":
            self._message_handler.error("Layer geometry type is not point.")
            return None

        if self._layer.epsg is None:
            self._message_handler.error("Layer has no EPSG defined.")
            return None

        if not isinstance(x, float):
            self._message_handler.error("x must be a float.")
            return None

        if not isinstance(y, float):
            self._message_handler.error("y must be a float.")
            return None

        return ToolboxFeature(
            {
                "geometry": {
                    "x": x,
                    "y": y,
                    "spatialReference": {
                        "wkid": self._layer.epsg,
                    },
                },
                "attributes": {
                    "workspace_id": self.workspace_id,
                },
            }
        )

    def new_polygon(
        self,
        rings: list[list[list[float]]],
        message_handler: MessageHandler,
    ) -> ToolboxFeature | None:

        if self.geometry_definition.geometry_type != "polygon":
            self._message_handler.error("Layer geometry type is not polygon.")
            return None

        if self._layer.epsg is None:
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

        return ToolboxFeature(
            {
                "geometry": {
                    "rings": rings,
                    "spatialReference": {
                        "wkid": self._layer.epsg,
                    },
                },
                "attributes": {
                    "workspace_id": self.workspace_id,
                },
            }
        )

    def new_polyline(
        self,
        paths: list[list[list[float]]],
        message_handler: MessageHandler,
    ) -> ToolboxFeature | None:

        if self.geometry_definition.geometry_type != "polyline":
            message_handler.error("Layer geometry type is not polyline.")
            return None

        if self._layer.epsg is None:
            message_handler.error("Layer has no EPSG defined.")
            return None

        if not isinstance(paths, list):
            message_handler.error("paths must be a list of paths.")
            return None

        for i, path in enumerate(paths):
            if not isinstance(path, list):
                message_handler.error(f"path[{i}] must be a list of coordinates")
                return None

            for j, coord in enumerate(path):
                if not isinstance(coord, list) or len(coord) != 2 or not all(isinstance(v, (int, float)) for v in coord):
                    message_handler.error(f"path[{i}][{j}] must be a list of two numbers [x, y]")
                    return None

        return ToolboxFeature(
            {
                "geometry": {
                    "paths": paths,
                    "spatialReference": {
                        "wkid": self._layer.epsg,
                    },
                },
                "attributes": {
                    "workspace_id": self.workspace_id,
                },
            }
        )
