from .gis import (
    ToolboxBoundingBox,
    ToolboxGIS,
    ToolboxLayer,
    ToolboxFeature,
)

from .messaging import MessageHandler


class InputLayer:
    def __init__(
        self,
        toolbox_epsg: int,
        gis: ToolboxGIS,
        layer: ToolboxLayer,
        globalid_field_name: str,
        message_handler: MessageHandler,
        workspace_id_field_name: str | None = None,
    ) -> None:

        if gis is None:
            raise ValueError("GIS cannot be None.")

        if layer is None:
            raise ValueError("layer cannot be None.")

        if toolbox_epsg is None:
            raise ValueError("toolbox_epsg cannot be None.")

        if not isinstance(gis, ToolboxGIS):
            raise ValueError("GIS must be an instance of ToolboxGIS.")

        if not isinstance(layer, ToolboxLayer):
            raise ValueError("layer must be an instance of ToolboxLayer.")

        if not isinstance(toolbox_epsg, int):
            raise ValueError("toolbox_epsg must be an integer.")

        if not layer.read_only:
            raise ValueError("Input layer must be read_only.")

        self.toolbox_epsg = toolbox_epsg
        self.globalid_field_name = globalid_field_name
        # Set for layers shared across workspaces (hosted input layers);
        # feature lookups are then restricted to the current workspace.
        self.workspace_id_field_name = workspace_id_field_name
        self.geometry_definition = layer.geometry_definition

        self._gis = gis
        self._layer = layer
        self._message_handler = message_handler

    def get_features(self, where: str, return_centroid: bool = False) -> list[ToolboxFeature] | None:

        return self._layer.get_features(
            where=where,
            required_epsg=self.toolbox_epsg,
            read_only=True,
            return_centroid=return_centroid,
            return_geometry=True,
        )

    def get_single_feature(self, where: str, return_centroid: bool = False) -> ToolboxFeature | None:

        return self._layer.get_single_feature(
            where=where,
            required_epsg=self.toolbox_epsg,
            read_only=True,
            return_centroid=return_centroid,
            return_geometry=True,
        )

    def get_features_within_bounding_box(
        self,
        bounding_box: ToolboxBoundingBox,
        out_fields: list[str] = ["*"],
        return_geometry: bool = True,
        return_centroid: bool = False,
        read_only: bool = True,
    ) -> list[ToolboxFeature] | None:

        return self._layer.get_features_within_bounding_box(
            required_epsg=self.toolbox_epsg,
            bounding_box=bounding_box,
            out_fields=out_fields,
            return_geometry=return_geometry,
            return_centroid=return_centroid,
            read_only=read_only,
        )
