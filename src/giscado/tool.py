from typing import Literal, Callable, get_args
import inspect

from arcgis.gis import GIS
from arcgis.features import Feature

from .layer import ToolboxLayer
from .messaging import MessageHandler


class ToolContext:

    def __init__(
        self,
        gis: GIS,
        workspace_id: str,
        epsg: int,
        workspace_feature: Feature,
        input_features: list[Feature] | None,
        output_layers: dict[str, ToolboxLayer],
        settings: dict[str, str | bool | int],
        message_handler: MessageHandler,
    ) -> None:

        self._gis = gis
        self._output_layers = output_layers

        self.workspace_id = workspace_id
        self.epsg = epsg
        self.workspace_feature = workspace_feature
        self.input_features = input_features
        self.settings = settings
        self.message = message_handler

        self.input_features_defined: bool = input_features is not None and len(input_features) > 0

    def get_output_layer(self, layer_name: str) -> ToolboxLayer | None:
        return self._output_layers.get(layer_name, None)


FeatureInputType = Literal["Multi", "Single", "None"]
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

    name: str = ""
    code: str = ""
    feature_input_type: FeatureInputType = "None"
    action: ToolAction = _no_action

    def __init__(
        self,
        name: str,
        code: str,
        feature_input_type: FeatureInputType = "None",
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

        self.name = name
        self.code = code
        self.feature_input_type = feature_input_type
        self.action = action

    def __call__(
        self,
        inputs: ToolContext,
    ):
        return self.action(inputs)
