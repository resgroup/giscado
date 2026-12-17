from typing import Any, Callable, get_args
import inspect

from .gis import ToolboxGIS, ToolboxLayer, ToolboxFeature
from .output import OutputLayer
from .input import InputLayer
from .messaging import MessageHandler
from .definitions import SettingValueType, FeatureInputType


class ToolContext:

    def __init__(
        self,
        gis: ToolboxGIS,
        workspace_id: str,
        toolbox_epsg: int,
        workspace_layer: ToolboxLayer,
        workspace_globalid_field_name: str,
        output_layers: dict[str, OutputLayer],
        input_layers: dict[str, InputLayer],
        feature_input_type: FeatureInputType,
        input_feature_ids: list[str] | None,
        input_features_layer_key: str | None,
        settings: dict[str, SettingValueType],
        message_handler: MessageHandler,
    ) -> None:

        self._gis = gis

        self._workspace_layer = workspace_layer
        self._workspace_globalid_field_name = workspace_globalid_field_name

        self._input_layers = input_layers
        self._output_layers = output_layers

        self._feature_input_type = feature_input_type
        self._input_feature_ids = input_feature_ids
        self._input_features_layer_key = input_features_layer_key

        self._message_handler = message_handler
        self._settings = settings

        self.workspace_id = workspace_id
        self.toolbox_epsg = toolbox_epsg

        # Populated by get_input_features() when requested features are not
        # found; the toolbox fails the queue item if this is non-empty.
        self.missing_input_feature_ids: list[str] = []

    @staticmethod
    def _normalise_guid(guid: str) -> str:
        return str(guid).strip().strip("{}").upper()

    @staticmethod
    def _build_input_features_where(
        globalid_field_name: str,
        input_feature_ids: list[str],
        workspace_id_field_name: str | None,
        workspace_id: str,
    ) -> str:

        ids = ",".join(f"'{fid}'" for fid in input_feature_ids)
        where = f"{globalid_field_name} IN ({ids})"

        if workspace_id_field_name:
            where += f" AND {workspace_id_field_name} = '{workspace_id}'"

        return where

    @staticmethod
    def _get_attribute_case_insensitive(attributes: dict[str, Any], name: str) -> Any:

        if name in attributes:
            return attributes[name]

        for key, value in attributes.items():
            if key.lower() == name.lower():
                return value

        return None

    @classmethod
    def _find_missing_feature_ids(cls, requested_ids: list[str], returned_ids: list[str | None]) -> list[str]:

        returned = {cls._normalise_guid(fid) for fid in returned_ids if fid is not None}
        return [fid for fid in requested_ids if cls._normalise_guid(fid) not in returned]

    def get_input_features(self, return_centroid=False) -> list[ToolboxFeature] | None:

        if self._feature_input_type in ("multi", "single"):

            if self._input_features_layer_key is None:
                self._message_handler.error(
                    f"Tool with feature input type '{self._feature_input_type}' must have an input_layer_key defined."
                )
                return None

            if self._input_feature_ids is None or len(self._input_feature_ids) == 0:
                self._message_handler.error(
                    f"No input feature IDs provided for tool with feature input type '{self._feature_input_type}'."
                )
                return None

            input_layer = self._input_layers[self._input_features_layer_key]

            input_layer_where = self._build_input_features_where(
                globalid_field_name=input_layer.globalid_field_name,
                input_feature_ids=self._input_feature_ids,
                workspace_id_field_name=input_layer.workspace_id_field_name,
                workspace_id=self.workspace_id,
            )

            input_features = input_layer.get_features(
                where=input_layer_where,
                return_centroid=return_centroid,
            )

            if input_features is None:
                self._message_handler.error(f"Failed to retrieve input features for workspace {self.workspace_id}.")
                return None

            missing = self._find_missing_feature_ids(
                requested_ids=self._input_feature_ids,
                returned_ids=[
                    self._get_attribute_case_insensitive(feature.to_dict()["attributes"], input_layer.globalid_field_name)
                    for feature in input_features
                ],
            )

            if missing:
                self.missing_input_feature_ids = missing
                self._message_handler.error(
                    f"{len(missing)} of {len(self._input_feature_ids)} input features were not found "
                    f"for workspace {self.workspace_id}: {', '.join(missing)}."
                )
                return None

            return input_features

        elif self._feature_input_type == "none":
            return None
        else:
            self._message_handler.error(f"Unknown tool feature input type: {self._feature_input_type}.")
            return None

    def get_setting(self, name: str) -> SettingValueType | None:
        return self._settings.get(name, None)

    def get_workspace_feature(
        self,
        required_epsg: int | None = None,
        return_centroid=True,
    ) -> ToolboxFeature | None:

        self._message_handler.info("Retrieving workspace feature...")

        if required_epsg is None:
            required_epsg = self.toolbox_epsg

        workspace_feature = self._workspace_layer.get_single_feature(
            where=f"{self._workspace_globalid_field_name} = '{self.workspace_id}'",
            required_epsg=required_epsg,
            return_centroid=return_centroid,
        )

        self._message_handler.info("Workspace feature retrieval complete.")

        if workspace_feature is None:
            self._message_handler.error(f"Failed to retrieve workspace feature for ID {self.workspace_id}.")
            return None

        return workspace_feature

    def get_output_layer(self, layer_name: str) -> OutputLayer | None:

        layer = self._output_layers.get(layer_name, None)

        if layer is None:
            self._message_handler.error(f"Output layer '{layer_name}' not found.")
            return None

        if layer.toolbox_epsg != self.toolbox_epsg:
            self._message_handler.error(
                f"Output layer '{layer_name}' has inconsistent Toolbox EPSG {layer.toolbox_epsg} "
                f"compared to Context Toolbox EPSG {self.toolbox_epsg}."
            )
            return None

        return layer

    def get_input_layer(self, layer_name: str) -> InputLayer | None:

        layer = self._input_layers.get(layer_name, None)

        if layer is None:
            self._message_handler.error(f"Input layer '{layer_name}' not found.")
            return None

        if layer.toolbox_epsg != self.toolbox_epsg:
            self._message_handler.error(
                f"Input layer '{layer_name}' has inconsistent Toolbox EPSG {layer.toolbox_epsg} "
                f"compared to Context Toolbox EPSG {self.toolbox_epsg}."
            )
            return None

        return layer

    def info(self, message: str) -> None:
        self._message_handler.info(message)

    def warning(self, message: str) -> None:
        self._message_handler.warning(message)

    def error(self, message: str) -> None:
        self._message_handler.error(message)

    def progress(self, message: str) -> None:
        self._message_handler.progress(message)


ToolAction = Callable[[ToolContext], bool]


def _is_valid_action(obj) -> bool:
    if not callable(obj):
        return False

    try:
        sig = inspect.signature(obj)
    except (TypeError, ValueError):
        return False

    params = list(sig.parameters.values())

    if len(params) != 1:
        return False

    return params[0].name == "context"


def _is_valid_feature_input(value: str) -> bool:
    return value in get_args(FeatureInputType)


def _no_action(context: ToolContext) -> bool:
    return True


class Tool:

    def __init__(
        self,
        name: str,
        code: str,
        input_layer_key: str | None = None,
        input_layer_globalid_field_name: str = "globalid",
        feature_input_type: FeatureInputType = "none",
        action: ToolAction = _no_action,
    ) -> None:

        if not name:
            raise ValueError("Tool must have a name.")

        if not code:
            raise ValueError("Tool must have a code.")

        if not _is_valid_feature_input(feature_input_type):
            raise ValueError("feature_input_type invalid.")

        if not _is_valid_action(action):
            raise ValueError("action must be a callable that accepts a single ToolContext argument.")

        if feature_input_type in ("multi", "single"):

            if not input_layer_key:
                raise ValueError("input_layer_key is required when feature_input_type is 'multi' or 'single'.")

            if not input_layer_globalid_field_name:
                raise ValueError("input_layer_globalid_field_name is required when feature_input_type is 'multi' or 'single'.")

        self.name = name
        self.code = code
        self.input_layer_key = input_layer_key
        self.input_layer_globalid_field_name = input_layer_globalid_field_name
        self.feature_input_type: FeatureInputType = feature_input_type
        self.action = action

    def __call__(
        self,
        inputs: ToolContext,
    ):
        return self.action(inputs)
