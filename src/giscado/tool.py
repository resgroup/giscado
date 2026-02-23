from typing import Literal, Callable, get_args
import inspect

from .gis import ToolboxGIS, ToolboxFeature
from .output import OutputLayer
from .messaging import MessageHandler
from .definitions import SettingValueType


class ToolContext:

    def __init__(
        self,
        gis: ToolboxGIS,
        workspace_id: str,
        epsg: int,
        workspace_feature: ToolboxFeature,
        input_features: list[ToolboxFeature] | None,
        output_layers: dict[str, OutputLayer],
        settings: dict[str, SettingValueType],
        message_handler: MessageHandler,
    ) -> None:

        self._gis = gis
        self._output_layers = output_layers
        self._message_handler = message_handler
        self._settings = settings

        self.workspace_id = workspace_id
        self.epsg = epsg
        self.workspace_feature = workspace_feature
        self.input_features = input_features

    def get_setting(self, name: str) -> SettingValueType | None:
        return self._settings.get(name, None)

    def get_output_layer(self, layer_name: str) -> OutputLayer | None:
        return self._output_layers.get(layer_name, None)

    def info(self, message: str) -> None:
        self._message_handler.info(message)

    def warning(self, message: str) -> None:
        self._message_handler.warning(message)

    def error(self, message: str) -> None:
        self._message_handler.error(message)

    def progress(self, message: str) -> None:
        self._message_handler.progress(message)


FeatureInputType = Literal["multi", "single", "none"]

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
        self.feature_input_type = feature_input_type
        self.action = action

    def __call__(
        self,
        inputs: ToolContext,
    ):
        return self.action(inputs)
