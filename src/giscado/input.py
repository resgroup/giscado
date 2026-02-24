from .gis import (
    ToolboxGIS,
    ToolboxLayer,
    ToolboxFeature,
)

from .messaging import MessageHandler


class InputLayer:
    def __init__(
        self,
        workspace_epsg: int,
        gis: ToolboxGIS,
        layer: ToolboxLayer,
        message_handler: MessageHandler,
    ) -> None:

        if gis is None:
            raise ValueError("GIS cannot be None.")

        if layer is None:
            raise ValueError("layer cannot be None.")

        if workspace_epsg is None:
            raise ValueError("workspace_epsg cannot be None.")

        if not isinstance(gis, ToolboxGIS):
            raise ValueError("GIS must be an instance of ToolboxGIS.")

        if not isinstance(layer, ToolboxLayer):
            raise ValueError("layer must be an instance of ToolboxLayer.")

        if not isinstance(workspace_epsg, int):
            raise ValueError("workspace_epsg must be an integer.")

        if not layer.read_only:
            raise ValueError("Input layer must be read_only.")

        self.workspace_epsg = workspace_epsg
        self._gis = gis
        self._layer = layer
        self._message_handler = message_handler

        self.geometry_definition = layer.geometry_definition

    def get_features(self, where: str) -> list[ToolboxFeature] | None:

        return self._layer.get_features(
            where=where,
            required_epsg=self.workspace_epsg,
            read_only=True,
        )

    def get_single_feature(self, where: str) -> ToolboxFeature | None:

        return self._layer.get_single_feature(
            where=where,
            required_epsg=self.workspace_epsg,
            read_only=True,
        )
